"""
detect.py — Main detection + tracking script.

Uses YOLOv8 (person class) + ByteTrack for multi-object tracking.
Processes each CCTV clip and emits structured events via emit.py.

Usage:
    python detect.py --clips <clip_dir> --layout <store_layout.json>
                     --pos <pos_transactions.csv> --output <events.jsonl>
                     [--camera-map CAM_1:cam1.mp4,CAM_2:cam2.mp4,...]
                     [--device cpu|cuda|mps]
                     [--skip-frames N]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import cv2

# ---------------------------------------------------------------------------
# Suppress YOLO verbose output unless debugging
# ---------------------------------------------------------------------------
os.environ.setdefault("YOLO_VERBOSE", "False")

try:
    from ultralytics import YOLO, settings as yolo_settings
    # Disable telemetry thread — prevents KeyboardInterrupt on Windows Python 3.14
    yolo_settings.update({"sync": False})
except ImportError:
    print("ERROR: ultralytics not installed. Run: pip install ultralytics")
    sys.exit(1)

from emit import EventEmitter, EventType, build_event
from zones import ZoneMapper
from staff import is_staff as classify_staff
from tracker import TrackerManager
from pos_correlator import POSCorrelator


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
PERSON_CLASS_ID     = 0
DWELL_EMIT_INTERVAL = 30        # emit ZONE_DWELL every 30 s of continuous dwell
QUEUE_DEPTH_ZONE    = "BILLING"
MIN_CONFIDENCE      = 0.35      # minimum detection confidence to process
CLIP_BASE_DATE      = "2026-04-10"  # date of the footage


# ---------------------------------------------------------------------------
# Camera → clip mapping defaults (CAM name → filename pattern)
# ---------------------------------------------------------------------------
DEFAULT_CAM_MAP = {
    "CAM_1": "CAM 1.mp4",
    "CAM_2": "CAM 2.mp4",
    "CAM_3": "CAM 3.mp4",
    "CAM_4": "CAM 4.mp4",
    "CAM_5": "CAM 5.mp4",
}

# Clip start times from video OSD timestamps (20:10 visible on footage)
CLIP_START_TIMES = {
    "CAM_1": "20:10:00",
    "CAM_2": "20:10:00",
    "CAM_3": "20:10:00",
    "CAM_4": "20:10:00",
    "CAM_5": "20:10:00",
}

# Zones where all occupants are treated as staff (skip customer tracking)
STAFF_ONLY_ZONES = {"STOCKROOM"}


def _parse_start_time(cam_id: str) -> datetime:
    t = CLIP_START_TIMES.get(cam_id, "10:00:00")
    dt = datetime.strptime(f"{CLIP_BASE_DATE}T{t}Z", "%Y-%m-%dT%H:%M:%SZ")
    return dt.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Per-visitor state tracking (zone transitions, dwell timers)
# ---------------------------------------------------------------------------
class VisitorState:
    def __init__(self):
        self.current_zone: Optional[str] = None
        self.zone_enter_time: Optional[datetime] = None
        self.last_dwell_emit: Optional[datetime] = None
        self.in_billing: bool = False
        self.billing_enter_time: Optional[datetime] = None
        self.is_staff: bool = False
        self.seq: int = 0


def _next_seq(state: VisitorState) -> int:
    state.seq += 1
    return state.seq


# ---------------------------------------------------------------------------
# Core processing function for a single clip
# ---------------------------------------------------------------------------
def process_clip(
    clip_path: str,
    camera_id: str,
    store_id: str,
    model: "YOLO",
    zone_mapper: ZoneMapper,
    tracker: TrackerManager,
    emitter: EventEmitter,
    pos_correlator: POSCorrelator,
    device: str = "cpu",
    skip_frames: int = 2,
) -> dict:
    """Process one camera clip and emit events. Returns stats dict."""

    cap = cv2.VideoCapture(clip_path)
    if not cap.isOpened():
        print(f"  [WARN] Cannot open {clip_path}")
        return {"frames": 0, "events": 0}

    fps        = cap.get(cv2.CAP_PROP_FPS) or 15.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    start_time = _parse_start_time(camera_id)
    is_entry_cam = zone_mapper.is_entry_camera(camera_id)
    entry_line_y = zone_mapper.get_entry_line_y(camera_id)

    # Per-visitor state for this clip
    visitor_states: dict[str, VisitorState] = defaultdict(VisitorState)
    # Track which track_ids were visible last frame (for exit detection)
    prev_track_ids: set[int] = set()
    # Billing zone occupancy for queue depth
    billing_occupants: set[str] = set()

    frame_idx  = 0
    event_count_before = emitter.count()

    print(f"  Processing {camera_id}: {Path(clip_path).name}  "
          f"({total_frames} frames @ {fps:.1f}fps)")

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_idx += 1
        # Skip frames to speed up processing
        if frame_idx % (skip_frames + 1) != 0:
            continue

        frame_h, frame_w = frame.shape[:2]
        now = start_time + timedelta(seconds=frame_idx / fps)

        # ----- Run YOLOv8 tracking -----
        results = model.track(
            frame,
            classes=[PERSON_CLASS_ID],
            persist=True,
            verbose=False,
            device=device,
            conf=MIN_CONFIDENCE,
            iou=0.45,
            tracker="bytetrack.yaml",
        )

        current_track_ids: set[int] = set()

        if results and results[0].boxes is not None:
            boxes = results[0].boxes
            ids   = boxes.id
            if ids is not None:
                for box_t, track_id_t, conf_t in zip(
                    boxes.xyxy, ids, boxes.conf
                ):
                    track_id  = int(track_id_t.item())
                    confidence = float(conf_t.item())
                    x1, y1, x2, y2 = [int(v) for v in box_t.tolist()]
                    # Clamp to frame
                    x1, y1 = max(0, x1), max(0, y1)
                    x2, y2 = min(frame_w-1, x2), min(frame_h-1, y2)

                    current_track_ids.add(track_id)

                    # Normalised centroid
                    cx_norm = ((x1 + x2) / 2) / frame_w
                    cy_norm = ((y1 + y2) / 2) / frame_h

                    # ----- Get / create visitor -----
                    visitor_id, is_new = tracker.get_or_create_visitor(
                        track_id, frame, x1, y1, x2, y2, now.timestamp()
                    )
                    state = visitor_states[visitor_id]

                    # Staff classification (only on first appearance)
                    if is_new:
                        # Stockroom occupants are always staff
                        zone_preview = zone_mapper.get_zone(camera_id, cx_norm, cy_norm)
                        if zone_preview in STAFF_ONLY_ZONES:
                            staff_flag = True
                        else:
                            staff_flag = classify_staff(frame, x1, y1, x2, y2, confidence)
                        state.is_staff = staff_flag

                    # ----- Entry/exit camera logic -----
                    if is_entry_cam:
                        if is_new:
                            direction = "ENTRY" if cy_norm < entry_line_y else "EXIT"
                            event_type = EventType.ENTRY if direction == "ENTRY" else EventType.EXIT
                            # Check re-entry
                            # (tracker.get_or_create already handles Re-ID;
                            #  if is_new but visitor already had EXIT → REENTRY)
                            # We detect reentry by checking if visitor has prior session
                            if state.seq > 0:
                                event_type = EventType.REENTRY

                            evt = build_event(
                                store_id=store_id,
                                camera_id=camera_id,
                                visitor_id=visitor_id,
                                event_type=event_type,
                                timestamp=now,
                                zone_id=None,
                                dwell_ms=0,
                                is_staff=state.is_staff,
                                confidence=confidence,
                                session_seq=_next_seq(state),
                            )
                            emitter.emit(evt)
                        continue  # entry camera: no zone-dwell logic

                    # ----- Zone-based cameras -----
                    zone = zone_mapper.get_zone(camera_id, cx_norm, cy_norm)

                    # Zone transition
                    if is_new or state.current_zone != zone:
                        # Emit ZONE_EXIT for previous zone
                        if state.current_zone and state.zone_enter_time:
                            dwell_ms = int((now - state.zone_enter_time).total_seconds() * 1000)
                            emitter.emit(build_event(
                                store_id=store_id, camera_id=camera_id,
                                visitor_id=visitor_id, event_type=EventType.ZONE_EXIT,
                                timestamp=now, zone_id=state.current_zone,
                                dwell_ms=dwell_ms, is_staff=state.is_staff,
                                confidence=confidence,
                                session_seq=_next_seq(state),
                            ))
                            # Billing zone exit → check conversion
                            if state.current_zone == QUEUE_DEPTH_ZONE:
                                billing_occupants.discard(visitor_id)
                                if not state.is_staff:
                                    if not pos_correlator.was_converted(now):
                                        emitter.emit(build_event(
                                            store_id=store_id, camera_id=camera_id,
                                            visitor_id=visitor_id,
                                            event_type=EventType.BILLING_QUEUE_ABANDON,
                                            timestamp=now, zone_id=QUEUE_DEPTH_ZONE,
                                            dwell_ms=dwell_ms, is_staff=False,
                                            confidence=confidence,
                                            session_seq=_next_seq(state),
                                        ))

                        # Emit ZONE_ENTER for new zone
                        state.current_zone   = zone
                        state.zone_enter_time = now
                        state.last_dwell_emit = now

                        # Check billing queue join
                        queue_depth = len(billing_occupants) if zone == QUEUE_DEPTH_ZONE else None
                        etype = EventType.ZONE_ENTER
                        if zone == QUEUE_DEPTH_ZONE and not state.is_staff:
                            billing_occupants.add(visitor_id)
                            if len(billing_occupants) > 1:
                                etype = EventType.BILLING_QUEUE_JOIN

                        emitter.emit(build_event(
                            store_id=store_id, camera_id=camera_id,
                            visitor_id=visitor_id, event_type=etype,
                            timestamp=now, zone_id=zone, dwell_ms=0,
                            is_staff=state.is_staff, confidence=confidence,
                            queue_depth=queue_depth,
                            session_seq=_next_seq(state),
                        ))

                    else:
                        # Same zone — check 30s dwell emit
                        if state.last_dwell_emit and state.zone_enter_time:
                            elapsed_since_enter = (now - state.zone_enter_time).total_seconds()
                            elapsed_since_last  = (now - state.last_dwell_emit).total_seconds()
                            if elapsed_since_enter >= DWELL_EMIT_INTERVAL and \
                               elapsed_since_last  >= DWELL_EMIT_INTERVAL:
                                dwell_ms = int(elapsed_since_enter * 1000)
                                emitter.emit(build_event(
                                    store_id=store_id, camera_id=camera_id,
                                    visitor_id=visitor_id,
                                    event_type=EventType.ZONE_DWELL,
                                    timestamp=now, zone_id=zone,
                                    dwell_ms=dwell_ms, is_staff=state.is_staff,
                                    confidence=confidence,
                                    session_seq=_next_seq(state),
                                ))
                                state.last_dwell_emit = now

        # ----- Detect disappeared tracks (EXIT) -----
        disappeared = prev_track_ids - current_track_ids
        for tid in disappeared:
            vid = tracker.mark_exited(tid, now.timestamp())
            if vid and vid in visitor_states:
                st = visitor_states[vid]
                if st.current_zone and st.zone_enter_time:
                    dwell_ms = int((now - st.zone_enter_time).total_seconds() * 1000)
                    emitter.emit(build_event(
                        store_id=store_id, camera_id=camera_id,
                        visitor_id=vid, event_type=EventType.ZONE_EXIT,
                        timestamp=now, zone_id=st.current_zone,
                        dwell_ms=dwell_ms, is_staff=st.is_staff,
                        confidence=0.5,
                        session_seq=_next_seq(st),
                    ))
                    billing_occupants.discard(vid)
                del visitor_states[vid]

        prev_track_ids = current_track_ids

        # Progress logging every 500 frames
        if frame_idx % 500 == 0:
            pct = frame_idx / max(1, total_frames) * 100
            print(f"    [{camera_id}] {frame_idx}/{total_frames} frames ({pct:.0f}%) "
                  f"| events: {emitter.count() - event_count_before}")

    cap.release()

    events_emitted = emitter.count() - event_count_before
    print(f"  ✓ {camera_id} done — {frame_idx} frames, {events_emitted} events")
    return {"frames": frame_idx, "events": events_emitted}


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Store Intelligence Detection Pipeline")
    parser.add_argument("--clips",    required=True,  help="Directory containing CCTV clip files")
    parser.add_argument("--layout",   required=True,  help="Path to store_layout.json")
    parser.add_argument("--pos",      required=True,  help="Path to pos_transactions.csv")
    parser.add_argument("--output",   required=True,  help="Output events.jsonl path")
    parser.add_argument("--device",   default="cpu",  help="Inference device: cpu|cuda|mps")
    parser.add_argument("--model",    default="yolov8s.pt", help="YOLO model weights")
    parser.add_argument("--skip-frames", type=int, default=2,
                        help="Process every N+1th frame (default 2 = every 3rd frame)")
    parser.add_argument("--camera-map", default="",
                        help="CAM_ID:filename pairs e.g. CAM_1:cam1.mp4,CAM_2:cam2.mp4")
    args = parser.parse_args()

    clips_dir = Path(args.clips)
    layout_path = args.layout
    pos_path = args.pos
    output_path = args.output

    # Build camera → file mapping
    cam_map = dict(DEFAULT_CAM_MAP)
    if args.camera_map:
        for pair in args.camera_map.split(","):
            if ":" in pair:
                k, v = pair.split(":", 1)
                cam_map[k.strip()] = v.strip()

    # Load components
    print(f"\n{'='*60}")
    print("  Store Intelligence — Detection Pipeline")
    print(f"{'='*60}")
    print(f"  Clips dir : {clips_dir}")
    print(f"  Output    : {output_path}")
    print(f"  Device    : {args.device}")
    print(f"  Model     : {args.model}")
    print()

    zone_mapper = ZoneMapper(layout_path)
    pos_correlator = POSCorrelator(pos_path)
    store_id = zone_mapper.get_store_id()

    print(f"  Store ID  : {store_id}")
    print(f"  POS txns  : {pos_correlator.transaction_count()}")
    print()

    # Load YOLO model
    print("  Loading YOLO model...")
    model = YOLO(args.model)
    print(f"  ✓ Model loaded: {args.model}\n")

    total_stats = {"clips": 0, "frames": 0, "events": 0}
    t0 = time.time()

    with EventEmitter(output_path) as emitter:
        for cam_id, filename in cam_map.items():
            clip_path = clips_dir / filename
            if not clip_path.exists():
                print(f"  [SKIP] {cam_id}: {clip_path} not found")
                continue

            tracker = TrackerManager(cam_id)
            stats = process_clip(
                clip_path=str(clip_path),
                camera_id=cam_id,
                store_id=store_id,
                model=model,
                zone_mapper=zone_mapper,
                tracker=tracker,
                emitter=emitter,
                pos_correlator=pos_correlator,
                device=args.device,
                skip_frames=args.skip_frames,
            )
            total_stats["clips"] += 1
            total_stats["frames"] += stats["frames"]
            total_stats["events"] += stats["events"]

    elapsed = time.time() - t0
    print(f"\n{'='*60}")
    print(f"  Pipeline complete in {elapsed:.1f}s")
    print(f"  Clips processed : {total_stats['clips']}")
    print(f"  Frames processed: {total_stats['frames']}")
    print(f"  Events emitted  : {total_stats['events']}")
    print(f"  Output file     : {output_path}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
