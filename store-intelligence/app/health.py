"""
health.py — Service health endpoint.
GET /health
Returns DB connectivity, last event timestamps per store, STALE_FEED warnings.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import func
from sqlalchemy.orm import Session

from database import EventRecord, is_db_healthy
from models import HealthResponse, StoreFeedStatus

_START_TIME = time.time()
STALE_FEED_SECONDS = 600  # 10 minutes


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_health(db: Session) -> HealthResponse:
    db_ok = is_db_healthy()

    stores_status: List[StoreFeedStatus] = []

    if db_ok:
        # Get all known store IDs
        store_ids_q = (
            db.query(func.distinct(EventRecord.store_id))
            .all()
        )
        store_ids = [r[0] for r in store_ids_q] or ["STORE_BLR_002"]

        now = datetime.now(timezone.utc)

        for store_id in store_ids:
            last_ts = (
                db.query(func.max(EventRecord.timestamp))
                .filter(EventRecord.store_id == store_id)
                .scalar()
            )

            if last_ts is None:
                feed_status = "NO_DATA"
            else:
                for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
                    try:
                        last_dt = datetime.strptime(last_ts, fmt).replace(tzinfo=timezone.utc)
                        lag = (now - last_dt).total_seconds()
                        feed_status = "STALE_FEED" if lag > STALE_FEED_SECONDS else "OK"
                        break
                    except ValueError:
                        continue
                else:
                    feed_status = "NO_DATA"

            stores_status.append(StoreFeedStatus(
                store_id=store_id,
                last_event_at=last_ts,
                feed_status=feed_status,
            ))
    else:
        stores_status.append(StoreFeedStatus(
            store_id="STORE_BLR_002",
            last_event_at=None,
            feed_status="NO_DATA",
        ))

    overall_status = "healthy" if db_ok else "degraded"
    uptime = round(time.time() - _START_TIME, 1)

    return HealthResponse(
        status=overall_status,
        db_connected=db_ok,
        uptime_seconds=uptime,
        stores=stores_status,
    )
