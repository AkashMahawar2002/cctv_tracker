"""
funnel.py — Session-based conversion funnel computation.
GET /stores/{store_id}/funnel

Key rules:
- Unit is visitor SESSION, not raw events.
- Re-entries must NOT double-count a visitor (unique visitor_id per stage).
- Stages: ENTRY → ZONE_VISIT → BILLING_QUEUE → PURCHASE
"""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy.orm import Session

from database import EventRecord
from models import FunnelResponse, FunnelStage


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_store_funnel(store_id: str, db: Session) -> FunnelResponse:
    """Compute the conversion funnel with session-level deduplication."""

    # Stage 1: All unique customer visitors (ENTRY events, not staff, no re-entries counted twice)
    all_entries = (
        db.query(EventRecord.visitor_id)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type == "ENTRY",
            EventRecord.is_staff == False,
        )
        .distinct()
        .all()
    )
    entered_visitors = {r.visitor_id for r in all_entries}

    # Stage 2: Visitors who visited at least one product zone
    zone_visitors_q = (
        db.query(EventRecord.visitor_id)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type.in_(["ZONE_ENTER", "ZONE_DWELL"]),
            EventRecord.is_staff == False,
            EventRecord.zone_id != None,
            EventRecord.zone_id.notin_(["ENTRY", "EXIT"]),
            EventRecord.visitor_id.in_(list(entered_visitors)),
        )
        .distinct()
        .all()
    )
    zone_visitors = {r.visitor_id for r in zone_visitors_q}

    # Stage 3: Visitors who entered the billing queue
    billing_visitors_q = (
        db.query(EventRecord.visitor_id)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type.in_(["BILLING_QUEUE_JOIN", "ZONE_ENTER"]),
            EventRecord.zone_id == "BILLING",
            EventRecord.is_staff == False,
            EventRecord.visitor_id.in_(entered_visitors),
        )
        .distinct()
        .all()
    )
    billing_visitors = {r.visitor_id for r in billing_visitors_q}

    # Stage 4: Visitors who completed a purchase (in billing but NOT abandoned)
    abandoned_q = (
        db.query(EventRecord.visitor_id)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type == "BILLING_QUEUE_ABANDON",
            EventRecord.is_staff == False,
        )
        .distinct()
        .all()
    )
    abandoned_visitors = {r.visitor_id for r in abandoned_q}
    purchased_visitors = billing_visitors - abandoned_visitors

    # Build funnel stages
    entry_count   = len(entered_visitors)
    zone_count    = len(zone_visitors)
    billing_count = len(billing_visitors)
    purchase_count= len(purchased_visitors)

    def drop_off(current: int, previous: int) -> float:
        if previous == 0:
            return 0.0
        return round((1 - current / previous) * 100, 2)

    return FunnelResponse(
        store_id=store_id,
        as_of=_utcnow_iso(),
        funnel=[
            FunnelStage(stage="ENTRY",         count=entry_count,   drop_off_pct=0.0),
            FunnelStage(stage="ZONE_VISIT",     count=zone_count,    drop_off_pct=drop_off(zone_count,    entry_count)),
            FunnelStage(stage="BILLING_QUEUE",  count=billing_count, drop_off_pct=drop_off(billing_count, zone_count)),
            FunnelStage(stage="PURCHASE",       count=purchase_count,drop_off_pct=drop_off(purchase_count,billing_count)),
        ],
    )
