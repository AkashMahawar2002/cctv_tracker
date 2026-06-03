# Store Intelligence — CHOICES.md

This document records the three major architectural decisions I made while building this system, the options I considered, what AI tools suggested, and my final reasoning.

---

## Decision 1: Detection Model Selection

### Options Considered

| Model | Pros | Cons |
|-------|------|------|
| **YOLOv8s** (chosen) | Fast, pre-trained on COCO persons, excellent community support, native ByteTrack integration in ultralytics | Slightly lower accuracy than RT-DETR on crowded scenes |
| RT-DETR | Higher accuracy on dense scenes, transformer-based | 3× slower on CPU, larger memory footprint |
| YOLOv9 | More recent architecture | Limited tracking integration, requires custom ByteTrack setup |
| MediaPipe | Very fast, runs on edge devices | Only detects skeleton keypoints, not suitable for zone classification |
| YOLOv8n (nano) | Extremely fast | Significant accuracy drop, struggles with partial occlusion |

### What AI Suggested

I asked Gemini to compare RT-DETR and YOLOv8 for retail CCTV person detection. It recommended RT-DETR citing its better performance on occluded and densely-packed scenes (relevant for the billing area), pointing to the DETA benchmark where RT-DETR-L scores 53.4 AP vs YOLOv8l at 52.9 AP.

### What I Chose and Why

**YOLOv8s** — and I partially disagreed with the AI.

The AP difference (~0.5 points) doesn't justify RT-DETR's 3× inference time penalty when running on CPU. In a retail store setting with typically 1–5 people in frame simultaneously, YOLOv8s at 15fps achieves adequate detection quality. The `ultralytics` library also has ByteTrack built-in via `model.track(..., tracker="bytetrack.yaml")`, eliminating a significant integration overhead.

For the partial occlusion case (billing queue), I compensated not by using a heavier model but by: (1) not dropping low-confidence detections, instead including confidence in the event schema, and (2) using the `iou=0.45` parameter to allow slightly overlapping bounding boxes.

**If I were deploying to 40 stores with GPU infrastructure:** RT-DETR-L on a T4 GPU would be the right choice. I documented this in DESIGN.md.

---

## Decision 2: Event Schema Design

### Options Considered

**Option A: Flat event per action** (chosen)
```json
{"event_type": "ZONE_DWELL", "zone_id": "SKINCARE", "dwell_ms": 45000, ...}
```

**Option B: Session-aggregated snapshot**
```json
{"visitor_id": "VIS_abc", "zones_visited": [...], "total_dwell": {...}}
```

**Option C: State-diff events**
```json
{"from_zone": "SKINCARE", "to_zone": "MAKEUP", "transition_time": "..."}
```

### What AI Suggested

ChatGPT suggested Option B (session-aggregated snapshots) arguing it reduces API query complexity — the API can just read sessions, not reconstruct them from events. It also noted that event sourcing (Option A) requires careful deduplication logic.

### What I Chose and Why

**Option A — flat event-per-action** with idempotency by `event_id`.

My reasoning against the AI's suggestion:

1. **Incremental ingestibility:** A session snapshot requires the entire session to be complete before it can be ingested. With flat events, the API receives partial information in real-time and can answer "what is the current queue depth?" right now, not after a visitor session ends.

2. **The problem statement explicitly defines the event schema** with `ENTRY`, `EXIT`, `ZONE_DWELL`, `BILLING_QUEUE_JOIN` etc. as discrete event types. Changing to session snapshots would break the scoring harness's test assertions.

3. **Auditability:** Individual events are debuggable. When a conversion rate is wrong, I can query events for a specific visitor_id and trace exactly what happened. Session snapshots obscure this.

4. **Deduplication cost is minimal:** SQLite unique constraint on `event_id` handles idempotency in a single index lookup.

The schema I implemented adds a `session_seq` field in metadata, which gives a partial benefit of Option B by making event ordering within a session queryable without requiring session aggregation.

---

## Decision 3: API Storage Engine

### Options Considered

| Storage | Pros | Cons |
|---------|------|------|
| **SQLite with WAL** (chosen) | Zero setup, embedded, works in Docker, no external service | Single-file, not suitable for >10 concurrent writers, limited horizontal scaling |
| PostgreSQL | Full ACID, high concurrency, JSON support, production-grade | Requires separate service container, more complex Docker setup |
| Redis | In-memory, extremely fast for time-series queries | Volatile (needs persistence config), not relational, harder to query |
| DuckDB | Excellent analytical queries, columnar storage | Relatively new, less FastAPI integration documentation |

### What AI Suggested

I asked Claude which storage engine to use. It recommended PostgreSQL, arguing that even for a take-home challenge, using PostgreSQL demonstrates production awareness and better prepares the system for the "40 live stores" scalability question that follow-up interviews typically ask.

### What I Chose and Why

**SQLite with WAL mode** — and I partially agreed with the AI, but chose differently.

**Why I disagreed:** The acceptance gate requires `docker compose up` to work on a clean machine. Adding PostgreSQL means: (1) a `db` service in docker-compose, (2) waiting for Postgres to start before the API, (3) connection string management, (4) potential data directory permission issues on Windows. All of these add failure points for a reviewer running the submission for the first time.

**The WAL compromise:** SQLite in WAL (Write-Ahead Log) mode allows multiple concurrent readers while a single writer operates, which is sufficient for this challenge where the detection pipeline writes and the API reads. WAL mode is enabled via `PRAGMA journal_mode=WAL` in `database.py`.

**The upgrade path I documented:** Switching to PostgreSQL requires only:
1. Change `DATABASE_URL` environment variable
2. Run `pip install psycopg2-binary`
3. Remove `connect_args={"check_same_thread": False}` from SQLAlchemy engine config

Everything else (models, queries, business logic) is abstracted by SQLAlchemy's ORM and remains unchanged. This is the correct trade-off: simplicity for the submission, with a clear and low-effort upgrade path.

**At 40 live stores with real-time ingestion:** I'd use TimescaleDB (a PostgreSQL extension optimised for time-series data) and implement event partitioning by store_id + date.

---

## Summary Table

| Decision | AI Recommended | My Choice | Agreement |
|----------|----------------|-----------|-----------|
| Detection model | RT-DETR-L | YOLOv8s | Partial — AI right about accuracy, wrong about priority |
| Event schema | Session snapshots | Flat events per action | Disagreed — real-time queryability is more important |
| Storage engine | PostgreSQL | SQLite + WAL | Partial — AI right about production, wrong for this submission |
