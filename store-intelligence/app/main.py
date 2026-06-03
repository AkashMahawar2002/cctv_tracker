"""
main.py — FastAPI entrypoint with structured logging middleware.
Runs via: uvicorn app.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, List

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from database import get_db, init_db, is_db_healthy
from ingestion import ingest_events
from metrics import get_store_metrics
from funnel import get_store_funnel
from heatmap import get_store_heatmap
from anomalies import get_anomalies
from health import get_health
from models import (
    Event, IngestResponse, StoreMetrics, FunnelResponse,
    HeatmapResponse, AnomalyResponse, HealthResponse, ErrorResponse
)

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format='{"time":"%(asctime)s","level":"%(levelname)s","message":%(message)s}',
    datefmt="%Y-%m-%dT%H:%M:%SZ",
)
logger = logging.getLogger("store_intelligence")


# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info('"Database initialized"')
    yield
    logger.info('"Shutting down"')


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Store Intelligence API",
    description="Real-time retail store analytics from CCTV event streams",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Structured logging middleware
# ---------------------------------------------------------------------------
@app.middleware("http")
async def logging_middleware(request: Request, call_next):
    trace_id   = str(uuid.uuid4())
    start_time = time.time()
    request.state.trace_id = trace_id

    response = await call_next(request)

    latency_ms  = int((time.time() - start_time) * 1000)
    store_id    = request.path_params.get("store_id", "")
    event_count = getattr(request.state, "event_count", None)

    log_data = {
        "trace_id":    trace_id,
        "store_id":    store_id,
        "endpoint":    request.url.path,
        "method":      request.method,
        "latency_ms":  latency_ms,
        "status_code": response.status_code,
    }
    if event_count is not None:
        log_data["event_count"] = event_count

    logger.info(json.dumps(log_data))
    response.headers["X-Trace-Id"] = trace_id
    return response


# ---------------------------------------------------------------------------
# Exception handlers (no raw stack traces)
# ---------------------------------------------------------------------------
@app.exception_handler(OperationalError)
async def db_error_handler(request: Request, exc: OperationalError):
    trace_id = getattr(request.state, "trace_id", str(uuid.uuid4()))
    return JSONResponse(
        status_code=503,
        content={"error": "SERVICE_UNAVAILABLE",
                 "message": "Database temporarily unavailable. Please retry.",
                 "trace_id": trace_id},
    )


@app.exception_handler(Exception)
async def general_error_handler(request: Request, exc: Exception):
    trace_id = getattr(request.state, "trace_id", str(uuid.uuid4()))
    logger.error(json.dumps({"trace_id": trace_id, "error": str(exc), "type": type(exc).__name__}))
    return JSONResponse(
        status_code=500,
        content={"error": "INTERNAL_ERROR",
                 "message": "An unexpected error occurred.",
                 "trace_id": trace_id},
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.post(
    "/events/ingest",
    response_model=IngestResponse,
    summary="Ingest a batch of detection events",
    description="Accepts up to 500 events. Idempotent by event_id. Returns partial success on malformed events.",
)
async def ingest(request: Request, raw_events: List[Any], db: Session = Depends(get_db)):
    """Per-item validation so one bad event doesn't reject the whole batch."""
    validated: List[Event] = []
    pre_errors: List[dict] = []

    for item in raw_events[:500]:  # cap at 500
        try:
            validated.append(Event.model_validate(item))
        except (ValidationError, Exception) as exc:
            pre_errors.append({
                "event_id": item.get("event_id", "unknown") if isinstance(item, dict) else "unknown",
                "error": str(exc),
            })

    request.state.event_count = len(validated)
    result = ingest_events(validated, db)
    result["errors"] = pre_errors + result.get("errors", [])
    return IngestResponse(**result)


@app.get(
    "/stores/{store_id}/metrics",
    response_model=StoreMetrics,
    summary="Real-time store KPIs",
)
async def metrics(store_id: str, db: Session = Depends(get_db)):
    return get_store_metrics(store_id, db)


@app.get(
    "/stores/{store_id}/funnel",
    response_model=FunnelResponse,
    summary="Session-based conversion funnel",
)
async def funnel(store_id: str, db: Session = Depends(get_db)):
    return get_store_funnel(store_id, db)


@app.get(
    "/stores/{store_id}/heatmap",
    response_model=HeatmapResponse,
    summary="Zone visit frequency heatmap (normalised 0-100)",
)
async def heatmap(store_id: str, db: Session = Depends(get_db)):
    return get_store_heatmap(store_id, db)


@app.get(
    "/stores/{store_id}/anomalies",
    response_model=AnomalyResponse,
    summary="Active operational anomalies",
)
async def anomalies(store_id: str, db: Session = Depends(get_db)):
    return get_anomalies(store_id, db)


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Service health — checked by on-call engineers",
)
async def health(db: Session = Depends(get_db)):
    return get_health(db)


@app.get("/", include_in_schema=False)
async def root():
    return {"service": "Store Intelligence API", "version": "1.0.0",
            "docs": "/docs", "health": "/health"}
