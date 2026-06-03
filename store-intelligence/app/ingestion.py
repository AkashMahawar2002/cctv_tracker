"""
ingestion.py — Event ingestion logic: validate, deduplicate, store.
POST /events/ingest is idempotent by event_id.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import EventRecord
from models import Event


def ingest_events(events: List[Event], db: Session) -> Dict[str, Any]:
    """
    Ingest a batch of events.
    - Idempotent by event_id (duplicates are silently counted, not errored).
    - Malformed events are reported in the errors list without failing the batch.
    Returns: {"ingested": int, "duplicates": int, "errors": list}
    """
    ingested = 0
    duplicates = 0
    errors: List[Dict[str, Any]] = []

    for event in events:
        try:
            record = EventRecord(
                event_id   = event.event_id,
                store_id   = event.store_id,
                camera_id  = event.camera_id,
                visitor_id = event.visitor_id,
                event_type = event.event_type.value,
                timestamp  = event.timestamp,
                zone_id    = event.zone_id,
                dwell_ms   = event.dwell_ms,
                is_staff   = event.is_staff,
                confidence = event.confidence,
                queue_depth = event.metadata.queue_depth,
                sku_zone   = event.metadata.sku_zone,
                session_seq = event.metadata.session_seq,
            )
            db.add(record)
            db.flush()  # check constraints without committing
            ingested += 1
        except IntegrityError:
            db.rollback()
            duplicates += 1
        except Exception as e:
            db.rollback()
            errors.append({
                "event_id": getattr(event, "event_id", "unknown"),
                "error": str(e),
            })

    db.commit()
    return {"ingested": ingested, "duplicates": duplicates, "errors": errors}
