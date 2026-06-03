"""Ingest all events from events.jsonl into the live API."""
import json, urllib.request, time

JSONL = "data/events.jsonl"
API   = "http://localhost:8000/events/ingest"

# Wait for API to be ready
for _ in range(10):
    try:
        urllib.request.urlopen("http://localhost:8000/health", timeout=2)
        break
    except:
        time.sleep(1)

events = []
with open(JSONL, encoding="utf-8") as f:
    for line in f:
        line = line.strip()
        if line:
            try:
                events.append(json.loads(line))
            except:
                pass

print(f"Loaded {len(events)} events from {JSONL}")

total_ingested = 0
chunk = 100
for i in range(0, len(events), chunk):
    batch = events[i:i+chunk]
    data  = json.dumps(batch).encode()
    req   = urllib.request.Request(API, data=data,
            headers={"Content-Type": "application/json"}, method="POST")
    r = json.loads(urllib.request.urlopen(req, timeout=10).read())
    total_ingested += r["ingested"]
    print(f"  Batch {i//chunk+1:02d}: +{r['ingested']:3d} ingested | dups={r['duplicates']} | errs={len(r['errors'])}")

print(f"\nDone: {total_ingested}/{len(events)} events ingested from real CCTV footage")
