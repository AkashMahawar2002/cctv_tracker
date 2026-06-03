"""
models.py — Pydantic event schema and API response models.
All inbound events are validated against the Event model.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
import uuid as uuid_lib


# ---------------------------------------------------------------------------
# Event types
# ---------------------------------------------------------------------------
class EventType(str, Enum):
    ENTRY                  = "ENTRY"
    EXIT                   = "EXIT"
    ZONE_ENTER             = "ZONE_ENTER"
    ZONE_EXIT              = "ZONE_EXIT"
    ZONE_DWELL             = "ZONE_DWELL"
    BILLING_QUEUE_JOIN     = "BILLING_QUEUE_JOIN"
    BILLING_QUEUE_ABANDON  = "BILLING_QUEUE_ABANDON"
    REENTRY                = "REENTRY"


# ---------------------------------------------------------------------------
# Inbound event schema
# ---------------------------------------------------------------------------
class EventMetadata(BaseModel):
    queue_depth:  Optional[int]   = None
    sku_zone:     Optional[str]   = None
    session_seq:  int             = 0


class Event(BaseModel):
    event_id:   str       = Field(..., description="UUID v4 — globally unique")
    store_id:   str       = Field(..., min_length=1)
    camera_id:  str       = Field(..., min_length=1)
    visitor_id: str       = Field(..., min_length=1)
    event_type: EventType
    timestamp:  str       = Field(..., description="ISO-8601 UTC string")
    zone_id:    Optional[str]  = None
    dwell_ms:   int       = Field(default=0, ge=0)
    is_staff:   bool      = False
    confidence: float     = Field(default=1.0, ge=0.0, le=1.0)
    metadata:   EventMetadata = Field(default_factory=EventMetadata)

    @field_validator("event_id")
    @classmethod
    def validate_uuid(cls, v: str) -> str:
        try:
            uuid_lib.UUID(v)
        except ValueError:
            raise ValueError(f"event_id must be a valid UUID: {v!r}")
        return v

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
            try:
                datetime.strptime(v, fmt)
                return v
            except ValueError:
                pass
        raise ValueError(f"timestamp must be ISO-8601 UTC: {v!r}")

    @model_validator(mode="after")
    def check_zone_required(self) -> "Event":
        # ENTRY / EXIT / REENTRY: zone_id should be null
        if self.event_type in (EventType.ENTRY, EventType.EXIT, EventType.REENTRY):
            pass  # zone_id is optional for these
        return self


class IngestRequest(BaseModel):
    events: List[Event] = Field(..., max_length=500)


# ---------------------------------------------------------------------------
# API response models
# ---------------------------------------------------------------------------
class IngestResponse(BaseModel):
    ingested:    int
    duplicates:  int
    errors:      List[Dict[str, Any]] = []


class ZoneDwellMetric(BaseModel):
    zone_id:       str
    avg_dwell_ms:  float
    visitor_count: int


class StoreMetrics(BaseModel):
    store_id:           str
    as_of:              str
    unique_visitors:    int
    conversion_rate:    float
    avg_dwell_per_zone: List[ZoneDwellMetric]
    current_queue_depth: int
    abandonment_rate:   float


class FunnelStage(BaseModel):
    stage:        str
    count:        int
    drop_off_pct: float


class FunnelResponse(BaseModel):
    store_id: str
    as_of:    str
    funnel:   List[FunnelStage]


class ZoneHeatmapEntry(BaseModel):
    zone_id:          str
    visit_frequency:  float   # normalised 0–100
    avg_dwell_ms:     float


class HeatmapResponse(BaseModel):
    store_id:         str
    as_of:            str
    data_confidence:  str   # HIGH | LOW
    zones:            List[ZoneHeatmapEntry]


class Anomaly(BaseModel):
    anomaly_type:     str
    severity:         str   # INFO | WARN | CRITICAL
    detail:           str
    suggested_action: str
    detected_at:      str


class AnomalyResponse(BaseModel):
    store_id:  str
    as_of:     str
    anomalies: List[Anomaly]


class StoreFeedStatus(BaseModel):
    store_id:            str
    last_event_at:       Optional[str]
    feed_status:         str   # OK | STALE_FEED | NO_DATA


class HealthResponse(BaseModel):
    status:        str   # healthy | degraded
    db_connected:  bool
    uptime_seconds: float
    stores:        List[StoreFeedStatus]
    version:       str = "1.0.0"


class ErrorResponse(BaseModel):
    error:    str
    message:  str
    trace_id: Optional[str] = None
