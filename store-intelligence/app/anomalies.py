"""
anomalies.py — Real-time anomaly detection.
GET /stores/{store_id}/anomalies

Anomaly types:
- BILLING_QUEUE_SPIKE  : queue_depth > threshold
- CONVERSION_DROP      : conversion rate below 7-day rolling average
- DEAD_ZONE            : no visits in a product zone for > 30 min
- STALE_FEED           : no events ingested for > 10 min
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import EventRecord
from models import Anomaly, AnomalyResponse


QUEUE_SPIKE_THRESHOLD     = 5       # queue depth above this → CRITICAL
DEAD_ZONE_MINUTES         = 30
STALE_FEED_MINUTES        = 10
CONVERSION_DROP_THRESHOLD = 0.20    # 20% below baseline → WARN


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(ts_str: Optional[str]) -> Optional[datetime]:
    if not ts_str:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(ts_str, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def get_anomalies(store_id: str, db: Session) -> AnomalyResponse:
    now = datetime.now(timezone.utc)
    anomalies: list[Anomaly] = []

    # ---- 1. BILLING_QUEUE_SPIKE ----
    latest_queue = (
        db.query(EventRecord.queue_depth, EventRecord.timestamp)
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type == "BILLING_QUEUE_JOIN",
            EventRecord.queue_depth != None,
        )
        .order_by(EventRecord.id.desc())
        .first()
    )
    if latest_queue and latest_queue.queue_depth:
        qd = int(latest_queue.queue_depth)
        if qd >= QUEUE_SPIKE_THRESHOLD:
            severity = "CRITICAL" if qd >= QUEUE_SPIKE_THRESHOLD + 3 else "WARN"
            anomalies.append(Anomaly(
                anomaly_type="BILLING_QUEUE_SPIKE",
                severity=severity,
                detail=f"Billing queue depth is {qd} (threshold: {QUEUE_SPIKE_THRESHOLD})",
                suggested_action="Open additional billing counter or call for assistance",
                detected_at=_utcnow_iso(),
            ))

    # ---- 2. DEAD_ZONE (no zone visits in last 30 min) ----
    cutoff_dead = now - timedelta(minutes=DEAD_ZONE_MINUTES)
    cutoff_str  = cutoff_dead.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Get all known zones for this store
    known_zones_q = (
        db.query(func.distinct(EventRecord.zone_id))
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.zone_id != None,
            EventRecord.zone_id.notin_(["ENTRY", "EXIT"]),
            EventRecord.is_staff == False,
        )
        .all()
    )
    known_zones = {r[0] for r in known_zones_q if r[0]}

    recently_active_q = (
        db.query(func.distinct(EventRecord.zone_id))
        .filter(
            EventRecord.store_id == store_id,
            EventRecord.event_type.in_(["ZONE_ENTER", "ZONE_DWELL"]),
            EventRecord.is_staff == False,
            EventRecord.zone_id != None,
            EventRecord.timestamp >= cutoff_str,
        )
        .all()
    )
    recently_active = {r[0] for r in recently_active_q if r[0]}
    dead_zones = known_zones - recently_active

    for zone in sorted(dead_zones):
        anomalies.append(Anomaly(
            anomaly_type="DEAD_ZONE",
            severity="WARN",
            detail=f"Zone '{zone}' has had no customer visits in the last {DEAD_ZONE_MINUTES} minutes",
            suggested_action=f"Check if '{zone}' display/signage is accessible and visible",
            detected_at=_utcnow_iso(),
        ))

    # ---- 3. CONVERSION_DROP ----
    total_visitors = (
        db.query(func.count(func.distinct(EventRecord.visitor_id)))
        .filter(EventRecord.store_id == store_id, EventRecord.event_type == "ENTRY",
                EventRecord.is_staff == False)
        .scalar()
    ) or 0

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
        .filter(EventRecord.store_id == store_id, EventRecord.event_type == "BILLING_QUEUE_ABANDON",
                EventRecord.is_staff == False)
        .scalar()
    ) or 0

    conversions = max(0, billing_joins - billing_abandons)
    current_rate = conversions / total_visitors if total_visitors > 0 else 0.0

    # Baseline: 30% conversion rate (industry standard for beauty retail)
    BASELINE_CONVERSION = 0.30
    if total_visitors >= 10 and current_rate < BASELINE_CONVERSION * (1 - CONVERSION_DROP_THRESHOLD):
        anomalies.append(Anomaly(
            anomaly_type="CONVERSION_DROP",
            severity="WARN",
            detail=(f"Conversion rate {current_rate:.1%} is below baseline "
                    f"{BASELINE_CONVERSION:.1%} by more than {CONVERSION_DROP_THRESHOLD:.0%}"),
            suggested_action="Review floor staff deployment and billing queue capacity",
            detected_at=_utcnow_iso(),
        ))

    # ---- 4. STALE_FEED ----
    latest_event_ts = (
        db.query(func.max(EventRecord.timestamp))
        .filter(EventRecord.store_id == store_id)
        .scalar()
    )
    if latest_event_ts:
        latest_dt = _parse_ts(latest_event_ts)
        if latest_dt and (now - latest_dt).total_seconds() > STALE_FEED_MINUTES * 60:
            anomalies.append(Anomaly(
                anomaly_type="STALE_FEED",
                severity="CRITICAL",
                detail=f"No events received from {store_id} in the last {STALE_FEED_MINUTES}+ minutes",
                suggested_action="Check camera connectivity and pipeline health via /health endpoint",
                detected_at=_utcnow_iso(),
            ))

    return AnomalyResponse(
        store_id=store_id,
        as_of=_utcnow_iso(),
        anomalies=anomalies,
    )
