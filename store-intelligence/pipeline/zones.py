"""
zones.py — Camera FOV to zone polygon mapping.
Uses normalized [0,1] coordinates so the mapping is resolution-independent.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Optional


def _point_in_polygon(px: float, py: float, polygon: list[list[float]]) -> bool:
    """Ray-casting algorithm for point-in-polygon test."""
    n = len(polygon)
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-9) + xi):
            inside = not inside
        j = i
    return inside


class ZoneMapper:
    """Maps a normalised bounding-box centroid to a zone name for a given camera."""

    def __init__(self, layout_path: str):
        with open(layout_path) as f:
            self._layout = json.load(f)
        self._polygons: dict = self._layout.get("zone_polygons", {})
        self._cameras: dict = self._layout.get("cameras", {})

    def get_zone(self, camera_id: str, cx_norm: float, cy_norm: float) -> Optional[str]:
        """Return the zone name for a normalised centroid (cx, cy) in [0,1]^2."""
        cam_polys = self._polygons.get(camera_id, {})
        # For entry cameras, ENTRY/EXIT is the only zone — handled separately
        primary = self._cameras.get(camera_id, {}).get("primary_zone", "MAIN_FLOOR")

        best_zone = primary  # default to camera's primary zone
        for zone_name, polygon in cam_polys.items():
            if _point_in_polygon(cx_norm, cy_norm, polygon):
                best_zone = zone_name
                break
        return best_zone

    def get_entry_line_y(self, camera_id: str) -> float:
        """Return normalised Y position of entry line for CAM_1 (entry camera)."""
        return self._cameras.get(camera_id, {}).get("entry_line_y_ratio", 0.5)

    def is_entry_camera(self, camera_id: str) -> bool:
        return self._cameras.get(camera_id, {}).get("primary_zone") == "ENTRY"

    def get_primary_zone(self, camera_id: str) -> str:
        return self._cameras.get(camera_id, {}).get("primary_zone", "MAIN_FLOOR")

    def get_store_id(self) -> str:
        return self._layout.get("store_id", "STORE_BLR_002")
