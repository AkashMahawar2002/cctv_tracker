"""
metrics.py — Real-time store metric computation.
GET /stores/{store_id}/metrics
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, and_
from sqlalchemy.orm import Session

from database import EventRecord
from models import StoreMetrics, ZoneDwellMetric


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_store_metrics(store_id: str, db: Session) -> StoreMetrics:
    """
    Compute live store metrics — never cached, always reads from DB.
    Excludes is_staff=True events from all customer metrics.
    """

    # 1. Unique customer visitors (exclude staff)
    unique_visitors_q = (
        db.query(func.count(func.distinct(EventRecord.visitor_id)))
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type == "ENTRY",
            EventRecord.is_staff == False,
        )
        .scalar()
    ) or 0

    # 2. Conversion rate — visitors who reached billing vs. those who abandoned
    billing_joins = (
        db.query(func.count(func.distinct(EventRecord.visitor_id)))
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type.in_(["BILLING_QUEUE_JOIN", "ZONE_ENTER"]),
            EventRecord.zone_id == "BILLING",
            EventRecord.is_staff == False,
        )
        .scalar()
    ) or 0

    billing_abandons = (
        db.query(func.count(func.distinct(EventRecord.visitor_id)))
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type == "BILLING_QUEUE_ABANDON",
            EventRecord.is_staff == False,
        )
        .scalar()
    ) or 0

    conversions = max(0, billing_joins - billing_abandons)
    conversion_rate = round(conversions / unique_visitors_q, 4) if unique_visitors_q > 0 else 0.0
    abandonment_rate = round(min(billing_abandons / billing_joins, 1.0), 4) if billing_joins > 0 else 0.0

    # 3. Avg dwell per zone
    dwell_records = (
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

    zone_dwell_totals: dict[str, list[int]] = defaultdict(list)
    zone_visitor_sets: dict[str, set]       = defaultdict(set)
    for rec in dwell_records:
        if rec.zone_id:
            zone_dwell_totals[rec.zone_id].append(rec.dwell_ms)
            zone_visitor_sets[rec.zone_id].add(rec.visitor_id)

    avg_dwell_per_zone: List[ZoneDwellMetric] = []
    for zone_id, dwells in zone_dwell_totals.items():
        avg_dwell_per_zone.append(ZoneDwellMetric(
            zone_id=zone_id,
            avg_dwell_ms=round(sum(dwells) / len(dwells), 1),
            visitor_count=len(zone_visitor_sets[zone_id]),
        ))
    avg_dwell_per_zone.sort(key=lambda z: z.avg_dwell_ms, reverse=True)

    # 4. Current queue depth (most recent BILLING_QUEUE_JOIN queue_depth value)
    latest_queue = (
        db.query(EventRecord.queue_depth)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type.in_(["BILLING_QUEUE_JOIN"]),
            EventRecord.queue_depth != None,
        )
        .order_by(EventRecord.id.desc())
        .first()
    )
    current_queue_depth = int(latest_queue[0]) if latest_queue and latest_queue[0] else 0

    # 5. Abandonment rate
    abandonment_rate = round(billing_abandons / billing_joins, 4) if billing_joins > 0 else 0.0

    return StoreMetrics(
        store_id=store_id,
        as_of=_utcnow_iso(),
        unique_visitors=unique_visitors_q,
        conversion_rate=conversion_rate,
        avg_dwell_per_zone=avg_dwell_per_zone,
        current_queue_depth=current_queue_depth,
        abandonment_rate=abandonment_rate,
    )
