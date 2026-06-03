"""
heatmap.py — Zone visit frequency and dwell heatmap.
GET /stores/{store_id}/heatmap
Normalises zone visit frequency to 0–100 scale for grid rendering.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import EventRecord
from models import HeatmapResponse, ZoneHeatmapEntry


LOW_DATA_SESSION_THRESHOLD = 20


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_store_heatmap(store_id: str, db: Session) -> HeatmapResponse:
    """Compute zone heatmap — visit frequency (normalised 0-100) and avg dwell."""

    # Get ZONE_EXIT records to measure actual dwell times per zone
    dwell_data = (
        db.query(EventRecord.zone_id, EventRecord.dwell_ms, EventRecord.visitor_id)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type == "ZONE_EXIT",
            EventRecord.is_staff == False,
            EventRecord.zone_id != None,
            EventRecord.dwell_ms > 0,
        )
        .all()
    )

    # Also count ZONE_ENTER to catch zones where EXIT was not recorded
    enter_data = (
        db.query(EventRecord.zone_id, EventRecord.visitor_id)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type == "ZONE_ENTER",
            EventRecord.is_staff == False,
            EventRecord.zone_id != None,
            EventRecord.zone_id.notin_(["ENTRY", "EXIT"]),
        )
        .all()
    )

    zone_visits:    dict[str, set]   = defaultdict(set)
    zone_dwells:    dict[str, list]  = defaultdict(list)

    for rec in dwell_data:
        if rec.zone_id:
            zone_visits[rec.zone_id].add(rec.visitor_id)
            zone_dwells[rec.zone_id].append(rec.dwell_ms)

    for rec in enter_data:
        if rec.zone_id:
            zone_visits[rec.zone_id].add(rec.visitor_id)

    if not zone_visits:
        return HeatmapResponse(
            store_id=store_id,
            as_of=_utcnow_iso(),
            data_confidence="LOW",
            zones=[],
        )

    # Normalise visit counts to 0–100
    max_visits = max(len(v) for v in zone_visits.values())
    total_unique_visitors = len(
        db.query(func.distinct(EventRecord.visitor_id))
        .filter(EventRecord.store_id == store_id, EventRecord.event_type == "ENTRY",
                EventRecord.is_staff == False)
        .all()
    )

    data_confidence = "HIGH" if total_unique_visitors >= LOW_DATA_SESSION_THRESHOLD else "LOW"

    zones = []
    for zone_id, visitors in sorted(zone_visits.items()):
        freq_normalised = round((len(visitors) / max_visits) * 100, 1) if max_visits > 0 else 0.0
        dwells = zone_dwells.get(zone_id, [])
        avg_dwell = round(sum(dwells) / len(dwells), 1) if dwells else 0.0
        zones.append(ZoneHeatmapEntry(
            zone_id=zone_id,
            visit_frequency=freq_normalised,
            avg_dwell_ms=avg_dwell,
        ))

    zones.sort(key=lambda z: z.visit_frequency, reverse=True)

    return HeatmapResponse(
        store_id=store_id,
        as_of=_utcnow_iso(),
        data_confidence=data_confidence,
        zones=zones,
    )
