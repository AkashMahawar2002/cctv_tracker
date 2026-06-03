"""
tracker.py — Visitor tracker with Re-ID for cross-session identity management.

Strategy:
- ByteTrack (via ultralytics) assigns per-frame track_ids.
- Within a clip, track_id → visitor_id is stable.
- For Re-ID across sessions (re-entry after EXIT):
  We store a compact appearance descriptor (colour histogram of the person crop).
  On new ENTRY, we compare against the descriptor bank of recently exited visitors.
  If cosine similarity > threshold → REENTRY event, same visitor_id.
"""
from __future__ import annotations
import hashlib
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np


REID_SIMILARITY_THRESHOLD = 0.82   # cosine sim above this = same person
REID_REENTRY_WINDOW_SECONDS = 600  # only compare against exits within 10 min
HISTOGRAM_BINS = 32


def _colour_histogram(frame: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> np.ndarray:
    """Compute normalised HSV colour histogram for a person crop."""
    crop = frame[max(0,y1):max(0,y2), max(0,x1):max(0,x2)]
    if crop.size == 0:
        return np.zeros(HISTOGRAM_BINS * 3, dtype=np.float32)
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    h_hist = cv2.calcHist([hsv], [0], None, [HISTOGRAM_BINS], [0, 180]).flatten()
    s_hist = cv2.calcHist([hsv], [1], None, [HISTOGRAM_BINS], [0, 256]).flatten()
    v_hist = cv2.calcHist([hsv], [2], None, [HISTOGRAM_BINS], [0, 256]).flatten()
    descriptor = np.concatenate([h_hist, s_hist, v_hist])
    norm = np.linalg.norm(descriptor)
    return descriptor / (norm + 1e-6)


def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))  # both are already L2-normalised


def _make_visitor_id(seed: str) -> str:
    h = hashlib.md5(seed.encode()).hexdigest()[:6]
    return f"VIS_{h}"


@dataclass
class VisitorRecord:
    visitor_id: str
    descriptor: np.ndarray
    is_active: bool = True
    entry_time: float = field(default_factory=time.time)
    exit_time: Optional[float] = None
    session_seq: int = 0
    last_zone: Optional[str] = None


class TrackerManager:
    """
    Maps ByteTrack track_ids to stable visitor_ids with Re-ID.
    """

    def __init__(self, camera_id: str):
        self.camera_id = camera_id
        self._track_to_visitor: dict[int, str] = {}         # track_id → visitor_id
        self._visitors: dict[str, VisitorRecord] = {}       # visitor_id → record
        self._exited: list[VisitorRecord] = []              # recently exited visitors

    def get_or_create_visitor(
        self,
        track_id: int,
        frame: np.ndarray,
        x1: int, y1: int, x2: int, y2: int,
        now: float,
    ) -> tuple[str, bool]:
        """
        Return (visitor_id, is_new_entry).
        is_new_entry=True if this is first time we see this track_id.
        """
        if track_id in self._track_to_visitor:
            return self._track_to_visitor[track_id], False

        # New track — compute descriptor for Re-ID
        descriptor = _colour_histogram(frame, x1, y1, x2, y2)
        reentry_visitor_id, is_reentry = self._check_reentry(descriptor, now)

        if is_reentry:
            visitor_id = reentry_visitor_id
            self._visitors[visitor_id].is_active = True
            self._visitors[visitor_id].exit_time = None
            self._visitors[visitor_id].session_seq += 1
        else:
            seed = f"{self.camera_id}_{track_id}_{now}"
            visitor_id = _make_visitor_id(seed)
            self._visitors[visitor_id] = VisitorRecord(
                visitor_id=visitor_id,
                descriptor=descriptor,
                entry_time=now,
            )

        self._track_to_visitor[track_id] = visitor_id
        return visitor_id, True  # new entry

    def _check_reentry(self, descriptor: np.ndarray, now: float) -> tuple[str, bool]:
        """Check if descriptor matches a recently exited visitor."""
        cutoff = now - REID_REENTRY_WINDOW_SECONDS
        best_sim, best_id = 0.0, None
        for rec in self._exited:
            if rec.exit_time and rec.exit_time < cutoff:
                continue
            sim = _cosine_similarity(descriptor, rec.descriptor)
            if sim > best_sim:
                best_sim, best_id = sim, rec.visitor_id

        if best_sim >= REID_SIMILARITY_THRESHOLD and best_id:
            self._exited = [r for r in self._exited if r.visitor_id != best_id]
            return best_id, True
        return "", False

    def mark_exited(self, track_id: int, now: float) -> Optional[str]:
        """Mark a track as exited. Returns visitor_id or None."""
        visitor_id = self._track_to_visitor.pop(track_id, None)
        if visitor_id and visitor_id in self._visitors:
            rec = self._visitors[visitor_id]
            rec.is_active = False
            rec.exit_time = now
            self._exited.append(rec)
        return visitor_id

    def get_visitor_id(self, track_id: int) -> Optional[str]:
        return self._track_to_visitor.get(track_id)

    def increment_seq(self, visitor_id: str) -> int:
        if visitor_id in self._visitors:
            self._visitors[visitor_id].session_seq += 1
            return self._visitors[visitor_id].session_seq
        return 0

    def set_last_zone(self, visitor_id: str, zone: str):
        if visitor_id in self._visitors:
            self._visitors[visitor_id].last_zone = zone

    def get_last_zone(self, visitor_id: str) -> Optional[str]:
        return self._visitors.get(visitor_id, VisitorRecord("", np.zeros(1))).last_zone

    def active_count(self) -> int:
        return sum(1 for r in self._visitors.values() if r.is_active)

    def get_active_track_ids(self) -> list[int]:
        return list(self._track_to_visitor.keys())
