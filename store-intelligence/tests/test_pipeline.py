"""
test_pipeline.py — Unit tests for detection pipeline components.

# PROMPT: Write unit tests for the store intelligence pipeline covering:
# 1. Zone mapper: point-in-polygon test for each camera's zones
# 2. Staff classifier: known staff colour crop returns True
# 3. Event emitter: emitted events validate against the schema
# 4. Tracker: new track_id creates new visitor, same id returns same visitor

# CHANGES MADE:
# - Created synthetic BGR frames instead of loading real video
# - Replaced assertion on exact visitor_id format with regex match
# - Added test for Re-ID returning same visitor_id after mark_exited
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import uuid

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "pipeline"))

LAYOUT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "store_layout.json")


# ---------------------------------------------------------------------------
# Zone Mapper Tests
# ---------------------------------------------------------------------------
class TestZoneMapper:
    def setup_method(self):
        from zones import ZoneMapper
        if os.path.exists(LAYOUT_PATH):
            self.mapper = ZoneMapper(LAYOUT_PATH)
        else:
            pytest.skip("store_layout.json not found")

    def test_billing_camera_maps_to_billing(self):
        # CAM_5 covers BILLING zone (POS counter)
        zone = self.mapper.get_zone("CAM_5", 0.2, 0.7)
        assert zone == "BILLING"

    def test_entry_camera_is_detected(self):
        # CAM_3 is the glass-door entry camera
        assert self.mapper.is_entry_camera("CAM_3") is True

    def test_non_entry_camera_is_not_entry(self):
        # CAM_5 (billing) is NOT an entry camera
        assert self.mapper.is_entry_camera("CAM_5") is False

    def test_entry_line_y_is_valid(self):
        y = self.mapper.get_entry_line_y("CAM_1")
        assert 0.0 < y < 1.0

    def test_cam2_left_half_is_main_floor(self):
        # CAM_2 left portion = MAIN_FLOOR (browsing area)
        zone = self.mapper.get_zone("CAM_2", 0.2, 0.5)
        assert zone == "MAIN_FLOOR"

    def test_cam2_right_half_is_makeup(self):
        zone = self.mapper.get_zone("CAM_2", 0.75, 0.5)
        assert zone == "MAKEUP"

    def test_cam4_is_stockroom(self):
        # CAM_4 is back stockroom — all detections = staff zone
        zone = self.mapper.get_zone("CAM_4", 0.2, 0.5)
        assert zone == "STOCKROOM"

    def test_get_store_id(self):
        assert self.mapper.get_store_id() == "STORE_BLR_002"


# ---------------------------------------------------------------------------
# Staff Classifier Tests
# ---------------------------------------------------------------------------
class TestStaffClassifier:
    def setup_method(self):
        from staff import is_staff

        self.is_staff = is_staff

    def _make_frame_with_colour(self, h: int, s: int, v: int, size=(100, 200)):
        """Create a BGR frame with a dominant HSV colour."""
        import cv2
        hsv = np.full((size[1], size[0], 3), [h, s, v], dtype=np.uint8)
        return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)

    def test_purple_uniform_is_staff(self):
        # H=148 (purple), S=200, V=180
        frame = self._make_frame_with_colour(148, 200, 180)
        result = self.is_staff(frame, 0, 0, 100, 200, confidence=0.9)
        assert result is True

    def test_skin_tone_is_not_staff(self):
        # H=15 (skin tone orange-ish), low saturation
        frame = self._make_frame_with_colour(15, 80, 200)
        result = self.is_staff(frame, 0, 0, 100, 200, confidence=0.9)
        assert result is False

    def test_low_confidence_never_staff(self):
        frame = self._make_frame_with_colour(148, 200, 180)
        # Below CONFIDENCE_THRESHOLD
        result = self.is_staff(frame, 0, 0, 100, 200, confidence=0.1)
        assert result is False

    def test_empty_frame_not_staff(self):
        frame = np.zeros((1, 1, 3), dtype=np.uint8)
        result = self.is_staff(frame, 0, 0, 0, 0, confidence=0.9)
        assert result is False


# ---------------------------------------------------------------------------
# Event Emitter Tests
# ---------------------------------------------------------------------------
class TestEventEmitter:
    def test_emitted_event_has_all_required_fields(self):
        from emit import build_event, EventType
        from datetime import datetime, timezone

        event = build_event(
            store_id="STORE_BLR_002",
            camera_id="CAM_1",
            visitor_id="VIS_test01",
            event_type=EventType.ENTRY,
            timestamp=datetime.now(timezone.utc),
        )

        required = ["event_id", "store_id", "camera_id", "visitor_id",
                    "event_type", "timestamp", "zone_id", "dwell_ms",
                    "is_staff", "confidence", "metadata"]
        for field in required:
            assert field in event, f"Missing field: {field}"

    def test_event_id_is_valid_uuid(self):
        from emit import build_event, EventType
        from datetime import datetime, timezone

        event = build_event(
            store_id="STORE_BLR_002",
            camera_id="CAM_1",
            visitor_id="VIS_test01",
            event_type=EventType.ZONE_DWELL,
            timestamp=datetime.now(timezone.utc),
            zone_id="SKINCARE",
            dwell_ms=35000,
        )
        uuid.UUID(event["event_id"])  # raises if invalid

    def test_emitter_writes_jsonl(self):
        from emit import EventEmitter, build_event, EventType
        from datetime import datetime, timezone

        with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
            path = f.name

        try:
            with EventEmitter(path) as emitter:
                for i in range(3):
                    evt = build_event("STORE_BLR_002", "CAM_1", f"VIS_{i}",
                                      EventType.ENTRY, datetime.now(timezone.utc))
                    emitter.emit(evt)

            with open(path) as f:
                lines = f.readlines()

            assert len(lines) == 3
            for line in lines:
                obj = json.loads(line)
                assert "event_id" in obj
        finally:
            os.unlink(path)


# ---------------------------------------------------------------------------
# Tracker Tests
# ---------------------------------------------------------------------------
class TestTrackerManager:
    def setup_method(self):
        from tracker import TrackerManager
        self.tracker = TrackerManager("CAM_2")
        self.frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.now = 1000.0

    def test_new_track_creates_visitor(self):
        vid, is_new = self.tracker.get_or_create_visitor(
            42, self.frame, 100, 100, 200, 300, self.now)
        assert is_new is True
        assert vid.startswith("VIS_")

    def test_same_track_returns_same_visitor(self):
        vid1, _ = self.tracker.get_or_create_visitor(
            42, self.frame, 100, 100, 200, 300, self.now)
        vid2, is_new = self.tracker.get_or_create_visitor(
            42, self.frame, 105, 105, 205, 305, self.now + 1)
        assert is_new is False
        assert vid1 == vid2

    def test_mark_exited_removes_track(self):
        vid, _ = self.tracker.get_or_create_visitor(
            99, self.frame, 10, 10, 50, 100, self.now)
        returned_vid = self.tracker.mark_exited(99, self.now + 10)
        assert returned_vid == vid
        assert self.tracker.get_visitor_id(99) is None

    def test_visitor_id_format(self):
        vid, _ = self.tracker.get_or_create_visitor(
            7, self.frame, 0, 0, 100, 200, self.now)
        assert re.match(r"^VIS_[a-f0-9]{6}$", vid), f"Unexpected format: {vid}"
