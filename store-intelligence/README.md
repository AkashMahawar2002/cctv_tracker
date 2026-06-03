# Store Intelligence API

**Offline retail analytics system** — from raw CCTV footage to a live store intelligence API.

Built for the Purplle Tech Challenge 2026 (Round 2).

**North Star Metric:** `Conversion Rate = Buyers ÷ Unique Visitors`

---

## 5-Command Setup

```bash
# 1. Clone and enter project
git clone <your-repo-url> store-intelligence && cd store-intelligence

# 2. Start the API + dashboard
docker compose up

# 3. Run the detection pipeline against CCTV clips
pip install ultralytics opencv-python-headless requests
bash pipeline/run.sh "path/to/CCTV Footage" data/events.jsonl

# 4. Feed events into the API (simulated real-time)
python pipeline/replay.py --events data/events.jsonl --speed 10

# 5. Open the live dashboard
open http://localhost:3000   # or http://localhost:3000 in browser
```

## Reviewer Quick Start

If you want the fastest end-to-end demo on this machine, use this order:

### One-command Windows demo (auto-start + replay)

```powershell
powershell -ExecutionPolicy Bypass -File .\start_local_demo.ps1
```

Useful options:

```powershell
# Skip replay if DB is already populated
powershell -ExecutionPolicy Bypass -File .\start_local_demo.ps1 -SkipReplay

# Preview commands without starting processes
powershell -ExecutionPolicy Bypass -File .\start_local_demo.ps1 -DryRun

# Stop local API + dashboard listeners
powershell -ExecutionPolicy Bypass -File .\stop_local_demo.ps1

# Preview what would be stopped
powershell -ExecutionPolicy Bypass -File .\stop_local_demo.ps1 -DryRun

# (Optional) include non-Python listeners on those ports
powershell -ExecutionPolicy Bypass -File .\stop_local_demo.ps1 -IncludeNonPython
```

### Manual reviewer flow

1. Start the stack with `docker compose up` from the project root.
2. In a second terminal, run the detector against the provided footage folder:

```powershell
python pipeline\detect.py `
  --clips "C:\Users\akash\OneDrive\Desktop\CCTV_traker\CCTV Footage-20260529T160731Z-3-00144614ea\CCTV Footage" `
  --layout data\store_layout.json `
  --pos data\pos_transactions.csv `
  --output data\events.jsonl `
  --device cpu `
  --skip-frames 2
```

3. Replay the generated events into the API:

```powershell
python pipeline\replay.py --events data\events.jsonl --speed 10
```

4. Open `http://localhost:3000` and wait a few seconds for the charts to populate.

For the assessment, the most important files to mention are [pipeline/detect.py](pipeline/detect.py), [app/main.py](app/main.py), [app/models.py](app/models.py), and [dashboard/index.html](dashboard/index.html).

## What’s Already Covered

- Detection and tracking pipeline: YOLOv8s, ByteTrack, zone mapping, staff filtering, Re-ID, and JSONL emission.
- Real-time intelligence APIs: ingest, metrics, funnel, heatmap, anomalies, and health endpoints.
- Event schema design: flat events with idempotent ingestion by `event_id`.
- Production readiness: Dockerized API/dashboard, WAL-backed SQLite, structured logging, and tests.
- AI-assisted engineering decisions: documented in [docs/DESIGN.md](docs/DESIGN.md) and [docs/CHOICES.md](docs/CHOICES.md).
- Live dashboard: polling-based real-time UI with KPI cards, funnel, heatmap, and anomaly feed.

## Remaining Demo Risks

- The pipeline run is still a separate step from `docker compose up`, so the dashboard will be empty until you replay events.
- The dashboard is hardcoded for `localhost:8000`, so it is meant for local review rather than deployment.
- The pipeline shell runner is Bash-based, so on Windows it is safer to call the Python scripts directly as shown above.

**API docs:** http://localhost:8000/docs  
**Live dashboard:** http://localhost:3000  
**Health check:** http://localhost:8000/health

---

## Architecture

```
Raw CCTV Clips (MP4)
       │  pipeline/detect.py (YOLOv8s + ByteTrack)
       ▼
  events.jsonl  ──POST──►  /events/ingest  ──►  SQLite
                                                    │
                          ┌─────────────────────────┤
                          ▼                         ▼
              GET /stores/{id}/metrics    GET /stores/{id}/funnel
              GET /stores/{id}/heatmap   GET /stores/{id}/anomalies
              GET /health
                          │
                          ▼
              dashboard/index.html (polls every 3s)
```

---

## Running the Detection Pipeline

### Prerequisites

```bash
pip install ultralytics opencv-python-headless numpy requests
```

### One-command run

```bash
bash pipeline/run.sh "path/to/CCTV Footage" data/events.jsonl
```

### Options

```bash
# Use GPU acceleration
DEVICE=cuda bash pipeline/run.sh "CCTV Footage" data/events.jsonl

# Process every frame (slower, more accurate)
SKIP_FRAMES=0 bash pipeline/run.sh "CCTV Footage" data/events.jsonl

# Windows users (PowerShell)
python pipeline/detect.py `
  --clips "CCTV Footage" `
  --layout data/store_layout.json `
  --pos data/pos_transactions.csv `
  --output data/events.jsonl `
  --device cpu `
  --skip-frames 2
```

Expected camera file names: `CAM 1.mp4`, `CAM 2.mp4`, `CAM 3.mp4`, `CAM 4.mp4`, `CAM 5.mp4`

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/events/ingest` | Ingest up to 500 events. Idempotent by `event_id`. |
| `GET`  | `/stores/{id}/metrics` | Real-time KPIs: visitors, conversion rate, queue depth |
| `GET`  | `/stores/{id}/funnel` | Session-based conversion funnel with drop-off % |
| `GET`  | `/stores/{id}/heatmap` | Zone visit frequency (normalised 0-100) + avg dwell |
| `GET`  | `/stores/{id}/anomalies` | Active anomalies with severity and suggested actions |
| `GET`  | `/health` | Service health, DB status, STALE_FEED detection |

**Store ID used in testing:** `STORE_BLR_002`

**Example:**
```bash
curl http://localhost:8000/stores/STORE_BLR_002/metrics
```

---

## Running Tests

```bash
# Install test dependencies
pip install fastapi uvicorn sqlalchemy pydantic pytest pytest-cov httpx

# Run all tests with coverage
pytest tests/ --cov=app --cov-report=term-missing -v

# Run specific test file
pytest tests/test_metrics.py -v
pytest tests/test_anomalies.py -v
pytest tests/test_pipeline.py -v
```

---

## Live Dashboard (Part E)

The dashboard at `http://localhost:3000` shows:
- 👥 Unique visitors counter (live)
- 📊 Conversion rate gauge
- 🔄 Billing queue ring indicator
- 📉 Conversion funnel with drop-off percentages
- 🗺️ Zone activity heatmap (normalised 0-100)
- ⚡ Active anomalies feed with severity badges

**To demo in real-time:**
```bash
# Terminal 1: API
docker compose up

# Terminal 2: Replay events
python pipeline/replay.py --events data/events.jsonl --speed 10

# Browser: open http://localhost:3000
```

---

## Project Structure

```
store-intelligence/
├── pipeline/
│   ├── detect.py          # Main detection + tracking (YOLOv8 + ByteTrack)
│   ├── tracker.py         # Re-ID with colour histogram similarity
│   ├── zones.py           # Polygon-based zone mapping (normalised coords)
│   ├── staff.py           # HSV-based staff uniform classifier
│   ├── emit.py            # Structured event builder + JSONL writer
│   ├── pos_correlator.py  # POS transaction correlation
│   ├── replay.py          # Real-time event replay for dashboard demo
│   └── run.sh             # One-command pipeline runner
├── app/
│   ├── main.py            # FastAPI entrypoint + structured logging middleware
│   ├── models.py          # Pydantic schemas (Event, all response models)
│   ├── database.py        # SQLAlchemy + SQLite WAL
│   ├── ingestion.py       # Idempotent batch ingest
│   ├── metrics.py         # Real-time KPI computation
│   ├── funnel.py          # Session-based conversion funnel
│   ├── heatmap.py         # Zone visit heatmap
│   ├── anomalies.py       # Anomaly detection (queue, dead zone, conversion drop)
│   ├── health.py          # Health + STALE_FEED detection
│   └── requirements.txt
├── dashboard/
│   └── index.html         # Live web dashboard (polls API every 3s)
├── tests/
│   ├── test_pipeline.py   # Detection components (with # PROMPT: headers)
│   ├── test_metrics.py    # API metrics, idempotency, edge cases
│   └── test_anomalies.py  # Anomaly detection tests
├── docs/
│   ├── DESIGN.md          # Architecture + AI-assisted decisions
│   └── CHOICES.md         # 3 key engineering decisions
├── data/
│   ├── store_layout.json  # Zone definitions (generated from Excel)
│   └── pos_transactions.csv
├── docker-compose.yml
├── Dockerfile
└── README.md              # This file
```

---

## Edge Cases Handled

| Edge Case | How Handled |
|-----------|-------------|
| Group entry | ByteTrack assigns separate track_id per person → separate ENTRY events |
| Staff movement | HSV upper-body crop classifier → `is_staff=True`, excluded from all customer metrics |
| Re-entry | Colour histogram Re-ID within 10-minute window → REENTRY event, same visitor_id |
| Partial occlusion | Low-confidence detections included with confidence field, not dropped |
| Camera overlap | Separate TrackerManager per camera; visitor_id convergence via Re-ID |
| Empty store | Returns 0 (not null) for all counts, empty arrays for zones |
| Billing queue | Queue depth tracked as set of active BILLING zone occupants |
| Zero purchases | conversion_rate = 0.0, abandonment_rate = 0.0 — API never crashes |

---

## Documentation

- [DESIGN.md](docs/DESIGN.md) — Full architecture + AI-assisted decisions
- [CHOICES.md](docs/CHOICES.md) — 3 engineering decisions with reasoning

---

*Store Intelligence API v1.0.0 — Purplle Tech Challenge 2026*
