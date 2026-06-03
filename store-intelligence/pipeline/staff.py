"""
staff.py — Staff classifier using dominant colour in the upper body region.
Purplle retail staff wear branded uniforms (typically purple/magenta tones).
We use HSV colour histogram on the upper-half crop of the bounding box.
"""
from __future__ import annotations
import cv2
import numpy as np


# HSV ranges for common Purplle staff uniform colours (purple / magenta / pink)
STAFF_HSV_RANGES = [
    # Hue, Sat_min, Val_min, Sat_max, Val_max
    {"h_lo": 130, "h_hi": 165, "s_lo": 50, "s_hi": 255, "v_lo": 50,  "v_hi": 255},  # purple/violet
    {"h_lo": 150, "h_hi": 179, "s_lo": 60, "s_hi": 255, "v_lo": 60,  "v_hi": 255},  # magenta/pink
    {"h_lo": 0,   "h_hi": 10,  "s_lo": 80, "s_hi": 255, "v_lo": 50,  "v_hi": 255},  # pink-red wrap-around
]

STAFF_PIXEL_RATIO_THRESHOLD = 0.18   # if >18% of upper-body pixels match staff colour → staff
CONFIDENCE_THRESHOLD = 0.5           # only classify staff when detection confidence is decent


def _dominant_staff_ratio(crop_bgr: np.ndarray) -> float:
    """Return the fraction of pixels in `crop_bgr` that match staff uniform colours."""
    if crop_bgr is None or crop_bgr.size == 0:
        return 0.0
    hsv = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for r in STAFF_HSV_RANGES:
        lo = np.array([r["h_lo"], r["s_lo"], r["v_lo"]], dtype=np.uint8)
        hi = np.array([r["h_hi"], r["s_hi"], r["v_hi"]], dtype=np.uint8)
        mask = cv2.bitwise_or(mask, cv2.inRange(hsv, lo, hi))
    return float(mask.sum() / 255) / (hsv.shape[0] * hsv.shape[1] + 1e-6)


def is_staff(frame: np.ndarray, x1: int, y1: int, x2: int, y2: int,
             confidence: float = 1.0) -> bool:
    """
    Classify whether a detected person is a staff member.
    Uses the upper 40% of the bounding box (torso area) for colour analysis.
    """
    if confidence < CONFIDENCE_THRESHOLD:
        return False  # don't classify uncertain detections as staff
    h = y2 - y1
    upper_y2 = y1 + max(1, int(h * 0.4))
    crop = frame[y1:upper_y2, x1:x2]
    ratio = _dominant_staff_ratio(crop)
    return ratio >= STAFF_PIXEL_RATIO_THRESHOLD
