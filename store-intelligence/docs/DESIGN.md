# Store Intelligence System — DESIGN.md

## Architecture Overview

The system is a complete end-to-end pipeline from raw CCTV footage to a live analytics API. It consists of four independent stages:

```
Raw CCTV Clips (MP4)
       │
       ▼
[Detection Layer] pipeline/detect.py
  YOLOv8s → ByteTrack → Zone Mapping → Staff Filter → Re-ID → Event Emitter
       │
       ▼  events.jsonl (NDJSON)
       │
       ▼
[Intelligence API] app/main.py (FastAPI)
  POST /events/ingest → SQLite (WAL mode)
  GET  /stores/{id}/metrics | /funnel | /heatmap | /anomalies | /health
       │
       ▼
[Live Dashboard] dashboard/index.html
  Polls API every 3s → real-time charts, heatmap, anomaly feed
```

### Component Responsibilities

**Detection Layer (`pipeline/`)**
- `detect.py` orchestrates the full pipeline per camera clip
- `zones.py` implements polygon-based zone mapping with normalised [0,1] coordinates. This is resolution-independent — if a camera is swapped out for a different resolution camera, zone definitions remain valid
- `tracker.py` wraps ByteTrack with a Re-ID layer using colour histograms + cosine similarity to handle cross-session visitor identity
- `staff.py` classifies uniform wearers using HSV colour analysis on the upper-body crop (torso region)
- `emit.py` builds validated event dicts matching the exact schema and writes to JSONL

**Intelligence API (`app/`)**
- Built with FastAPI for async I/O, auto-generated OpenAPI docs, and Pydantic validation
- SQLite with WAL mode — allows concurrent reads while writes happen, sufficient for 5-clip test scenario with clear upgrade path to PostgreSQL
- Every ingest is idempotent by `event_id` — safe to retry on network failures
- Structured JSON logging on every request: trace_id, store_id, endpoint, latency_ms, status_code

**Live Dashboard (`dashboard/`)**
- Pure HTML + JavaScript — no build step required
- Polls the API every 3 seconds for real-time updates
- Visualises: visitor count, conversion gauge, billing queue ring, conversion funnel bars, zone heatmap, anomaly feed

---

## AI-Assisted Decisions

### 1. Zone Coordinate System Design

**Decision:** Use normalised [0,1] floating-point coordinates instead of absolute pixel coordinates for zone polygon definitions.

**How AI helped:** I asked Claude to review my initial zone mapping approach which used absolute pixel coordinates (e.g., `[(0, 0), (960, 0), (960, 1080), (0, 1080)]`). Claude pointed out that this creates a maintenance burden — if a camera is replaced with a different resolution model (common in retail), all zone definitions break. It suggested normalising to [0,1] so the polygon logic is applied after multiplying by frame dimensions.

**What I did:** I adopted this suggestion. See `zones.py` line where centroid is normalised: `cx_norm = ((x1 + x2) / 2) / frame_w`. I agreed with this reasoning — retail CCTV infrastructure is frequently upgraded and this decouples the zone logic from hardware specs.

### 2. Re-ID Approach: Colour Histogram vs. Deep Embedding

**Decision:** Use HSV colour histograms + cosine similarity instead of a deep Re-ID model (OSNet/torchreid).

**How AI helped:** When I asked about Re-ID options, Gemini recommended OSNet (a deep re-identification network) for best accuracy. It explained that OSNet achieves ~85% Rank-1 accuracy on Market-1501.

**Where I overrode the AI:** I chose not to use OSNet for this challenge because:
1. OSNet requires downloading ~24MB weights and a GPU for real-time performance
2. For 20-minute retail clips at 15fps, the simpler colour histogram approach works well — customers rarely change clothes between entry and re-entry
3. Colour histograms run entirely in CPU with NumPy, no additional dependencies

**Trade-off I accepted:** The colour histogram approach may fail if two customers wear identically-coloured outfits, or if a customer changes jackets. For a production system, I'd upgrade to OSNet or a CLIP-based Re-ID on GPU infrastructure.

### 3. Anomaly Threshold Calibration

**Decision:** Set `BILLING_QUEUE_SPIKE` threshold at queue_depth > 5.

**How AI helped:** I described the queuing scenario to ChatGPT and asked it to recommend a threshold. It applied M/M/1 queuing theory: with a mean service time of ~3 minutes per customer and typical billing counter capacity, a queue of 5+ people implies a wait time exceeding 15 minutes — a significant abandonment risk.

**What I validated:** I reviewed the POS transaction data from Brigade_Bangalore (10 April 2026) — it shows ~24 transactions over 8 hours (avg 3 per hour), which supports moderate queue depth thresholds. I kept the threshold at 5 as the AI suggested, noting it's configurable via environment variables in production.

---

## Data Flow Diagram

```
Frame (1920×1080 @ 15fps)
    │
    ├── YOLOv8s inference → bounding boxes + confidences
    │
    ├── ByteTrack → stable track_ids across frames
    │
    ├── For each tracked person:
    │     ├── Normalise centroid → (cx_norm, cy_norm)
    │     ├── ZoneMapper.get_zone(camera_id, cx_norm, cy_norm) → zone_name
    │     ├── Staff.classify(frame, bbox) → is_staff bool
    │     ├── TrackerManager.get_or_create(track_id) → visitor_id
    │     └── State machine: track zone transitions → emit events
    │
    └── EventEmitter.emit(event_dict) → events.jsonl
```

## Key Design Trade-offs

| Decision | Chosen | Alternative | Why |
|----------|--------|-------------|-----|
| Storage | SQLite WAL | PostgreSQL | Zero setup, Docker-friendly, sufficient for test scale |
| Re-ID | Colour histogram | OSNet deep embedding | No GPU required, fast, adequate for 20-min clips |
| Staff detection | HSV upper-body crop | Pose estimation + classifier | Simpler, no additional model weights |
| Zone mapping | Polygon ray-casting | ML-based zone classifier | Deterministic, debuggable, no training data needed |
| Event format | JSONL flat file | Kafka stream | Kafka overkill for offline processing; JSONL is simple and debuggable |
