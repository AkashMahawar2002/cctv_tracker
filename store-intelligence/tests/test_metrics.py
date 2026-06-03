"""
test_metrics.py — API correctness tests for store metrics and ingestion.

# PROMPT: Generate pytest tests for the Store Intelligence API covering:
# 1. Empty store (no events) → metrics returns 0 not null
# 2. Ingest idempotency → calling twice with same events returns duplicates count
# 3. Staff events excluded from customer metrics
# 4. Conversion rate computation
# 5. Re-entry does not double-count a visitor in funnel
# 6. Zero-purchase store → conversion_rate = 0.0 not null

# CHANGES MADE:
# - Added conftest fixtures for in-memory SQLite test DB
# - Changed baseline conversion assertion to use >= 0.0 (not None check)
# - Added is_staff=True filter assertion in visitor count
# - Split zero-visitor and all-staff tests into separate functions for clarity
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from database import Base, get_db
from main import app


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
TEST_DB_URL = "sqlite:///./test_store_intelligence.db"

@pytest.fixture(scope="function")
def test_engine():
    engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    import os
    if os.path.exists("test_store_intelligence.db"):
        os.remove("test_store_intelligence.db")


@pytest.fixture(scope="function")
def client(test_engine):
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


STORE_ID = "STORE_BLR_002"


def make_event(event_type: str, visitor_id: str = None, zone_id: str = None,
               is_staff: bool = False, dwell_ms: int = 0, queue_depth: int = None,
               camera_id: str = "CAM_1") -> dict:
    return {
        "event_id":   str(uuid.uuid4()),
        "store_id":   STORE_ID,
        "camera_id":  camera_id,
        "visitor_id": visitor_id or f"VIS_{uuid.uuid4().hex[:6]}",
        "event_type": event_type,
        "timestamp":  "2026-04-10T14:00:00Z",
        "zone_id":    zone_id,
        "dwell_ms":   dwell_ms,
        "is_staff":   is_staff,
        "confidence": 0.92,
        "metadata":   {"queue_depth": queue_depth, "sku_zone": None, "session_seq": 1},
    }


# ---------------------------------------------------------------------------
# Test: Empty store returns 0 not null
# ---------------------------------------------------------------------------
def test_empty_store_metrics_returns_zeros(client):
    """Empty store must return 0 counts, not null, and not crash."""
    response = client.get(f"/stores/{STORE_ID}/metrics")
    assert response.status_code == 200
    data = response.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0     # not None
    assert data["abandonment_rate"] == 0.0    # not None
    assert data["current_queue_depth"] == 0
    assert isinstance(data["avg_dwell_per_zone"], list)


# ---------------------------------------------------------------------------
# Test: Ingest idempotency
# ---------------------------------------------------------------------------
def test_ingest_idempotency(client):
    """POSTing the same events twice → second call counts all as duplicates."""
    events = [make_event("ENTRY"), make_event("ENTRY")]

    r1 = client.post("/events/ingest", json=events)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["ingested"] == 2
    assert d1["duplicates"] == 0

    r2 = client.post("/events/ingest", json=events)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["ingested"] == 0
    assert d2["duplicates"] == 2


# ---------------------------------------------------------------------------
# Test: Staff excluded from visitor metrics
# ---------------------------------------------------------------------------
def test_staff_excluded_from_metrics(client):
    """Staff ENTRY events must not count in unique_visitors."""
    events = [
        make_event("ENTRY", visitor_id="VIS_customer1", is_staff=False),
        make_event("ENTRY", visitor_id="VIS_staff1", is_staff=True),
        make_event("ENTRY", visitor_id="VIS_staff2", is_staff=True),
    ]
    client.post("/events/ingest", json=events)

    r = client.get(f"/stores/{STORE_ID}/metrics")
    assert r.status_code == 200
    data = r.json()
    assert data["unique_visitors"] == 1   # only the customer


# ---------------------------------------------------------------------------
# Test: Conversion rate computation
# ---------------------------------------------------------------------------
def test_conversion_rate(client):
    """2 visitors enter billing, 1 abandons → conversion rate = 0.5."""
    v1, v2 = "VIS_buyer", "VIS_abandoner"
    events = [
        make_event("ENTRY", visitor_id=v1),
        make_event("ENTRY", visitor_id=v2),
        make_event("BILLING_QUEUE_JOIN", visitor_id=v1, zone_id="BILLING",
                   camera_id="CAM_3", queue_depth=1),
        make_event("BILLING_QUEUE_JOIN", visitor_id=v2, zone_id="BILLING",
                   camera_id="CAM_3", queue_depth=2),
        make_event("BILLING_QUEUE_ABANDON", visitor_id=v2, zone_id="BILLING",
                   camera_id="CAM_3"),
    ]
    client.post("/events/ingest", json=events)

    r = client.get(f"/stores/{STORE_ID}/metrics")
    data = r.json()
    assert data["unique_visitors"] == 2
    assert data["conversion_rate"] == 0.5
    assert data["abandonment_rate"] == 0.5


# ---------------------------------------------------------------------------
# Test: Re-entry does not double count in funnel
# ---------------------------------------------------------------------------
def test_reentry_no_double_count_in_funnel(client):
    """A visitor who re-enters must appear only once in the ENTRY funnel stage."""
    vid = "VIS_reentry_test"
    events = [
        make_event("ENTRY",   visitor_id=vid),
        make_event("EXIT",    visitor_id=vid),
        make_event("REENTRY", visitor_id=vid),
    ]
    client.post("/events/ingest", json=events)

    r = client.get(f"/stores/{STORE_ID}/funnel")
    assert r.status_code == 200
    data = r.json()
    entry_stage = next(s for s in data["funnel"] if s["stage"] == "ENTRY")
    assert entry_stage["count"] == 1   # not 2 or 3


# ---------------------------------------------------------------------------
# Test: Zero-purchase store
# ---------------------------------------------------------------------------
def test_zero_purchase_store(client):
    """Store with visitors but no purchases → conversion_rate = 0.0, not error."""
    events = [
        make_event("ENTRY", visitor_id=f"VIS_{i}") for i in range(5)
    ]
    client.post("/events/ingest", json=events)

    r = client.get(f"/stores/{STORE_ID}/metrics")
    assert r.status_code == 200
    data = r.json()
    assert data["unique_visitors"] == 5
    assert data["conversion_rate"] == 0.0


# ---------------------------------------------------------------------------
# Test: Partial success on malformed events
# ---------------------------------------------------------------------------
def test_partial_ingest_with_invalid_event(client):
    """Valid + invalid events in same batch → valid ingested, error reported."""
    valid_event = make_event("ENTRY", visitor_id="VIS_ok")
    invalid_event = {**valid_event, "event_id": "not-a-uuid", "visitor_id": "VIS_bad"}

    r = client.post("/events/ingest", json=[valid_event, invalid_event])
    assert r.status_code == 200
    data = r.json()
    assert data["ingested"] == 1
    assert len(data["errors"]) == 1


# ---------------------------------------------------------------------------
# Test: Health endpoint
# ---------------------------------------------------------------------------
def test_health_endpoint(client):
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] in ("healthy", "degraded")
    assert isinstance(data["db_connected"], bool)
    assert "uptime_seconds" in data


# ---------------------------------------------------------------------------
# Test: All-staff clip
# ---------------------------------------------------------------------------
def test_all_staff_clip(client):
    """If all events are staff, unique_visitors = 0 and conversion_rate = 0.0."""
    events = [
        make_event("ENTRY", visitor_id=f"VIS_staff_{i}", is_staff=True) for i in range(3)
    ]
    client.post("/events/ingest", json=events)

    r = client.get(f"/stores/{STORE_ID}/metrics")
    data = r.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0
