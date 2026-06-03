"""
generate_demo_events.py — Seeds the API with realistic synthetic events
for live dashboard demonstration while the real detection pipeline runs.

Simulates a 2-hour store session with:
- 47 customer entries
- Zone browsing (SKINCARE, MAKEUP, BILLING, ACCESSORIES, MAIN_FLOOR)
- 12 billing queue joins, 4 abandonments  
- 3 staff members
- 2 re-entries
- Queue spike (8 people at 21:35)
"""
import json
import uuid
import random
import urllib.request
from datetime import datetime, timezone, timedelta

API = "http://localhost:8000"
STORE = "STORE_BLR_002"

random.seed(42)

def ts(dt): return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
def ev(type_, visitor, cam, zone=None, dwell=0, staff=False, conf=0.92, queue=None, seq=1):
    return {
        "event_id":   str(uuid.uuid4()),
        "store_id":   STORE,
        "camera_id":  cam,
        "visitor_id": visitor,
        "event_type": type_,
        "timestamp":  ts(now),
        "zone_id":    zone,
        "dwell_ms":   dwell,
        "is_staff":   staff,
        "confidence": round(conf, 2),
        "metadata":   {"queue_depth": queue, "sku_zone": zone, "session_seq": seq},
    }

def post(events):
    body = json.dumps(events).encode()
    req = urllib.request.Request(f"{API}/events/ingest", data=body,
        headers={"Content-Type": "application/json"}, method="POST")
    r = urllib.request.urlopen(req, timeout=5)
    return json.loads(r.read())

# ── Base time: 10 April 2026, 20:10 UTC ─────────────────────────────────────
base = datetime(2026, 4, 10, 20, 10, 0, tzinfo=timezone.utc)

total_ingested = 0
events = []

# ── 3 staff members arrive first ────────────────────────────────────────────
now = base
for i in range(3):
    now += timedelta(seconds=random.randint(10, 60))
    sid = f"VIS_staff{i+1:02d}"
    events.append(ev("ENTRY", sid, "CAM_3", staff=True, conf=0.97, seq=1))

# ── 47 customer sessions ─────────────────────────────────────────────────────
zones_seq = ["SKINCARE","MAKEUP","ACCESSORIES","MAIN_FLOOR","BILLING"]
cam_for_zone = {"SKINCARE":"CAM_1","MAKEUP":"CAM_2","ACCESSORIES":"CAM_5",
                "MAIN_FLOOR":"CAM_2","BILLING":"CAM_5","STOCKROOM":"CAM_4"}

billing_occupants = []
buyers = 0

for i in range(47):
    now = base + timedelta(minutes=random.uniform(0, 120))
    vid = f"VIS_{uuid.uuid4().hex[:6]}"
    
    # ENTRY
    events.append(ev("ENTRY", vid, "CAM_3", conf=random.uniform(0.80,0.99), seq=1))
    seq = 2

    # Browse 1–3 zones
    visited = random.sample(zones_seq[:-1], k=random.randint(1,3))
    for z in visited:
        cam = cam_for_zone[z]
        now += timedelta(seconds=random.randint(5, 30))
        events.append(ev("ZONE_ENTER", vid, cam, zone=z, conf=random.uniform(0.75,0.95), seq=seq)); seq+=1
        dwell_s = random.randint(30, 300)
        now += timedelta(seconds=dwell_s)
        events.append(ev("ZONE_EXIT", vid, cam, zone=z, dwell=dwell_s*1000,
                         conf=random.uniform(0.75,0.95), seq=seq)); seq+=1

    # 60% chance goes to billing
    if random.random() < 0.60:
        now += timedelta(seconds=random.randint(10, 60))
        qd = len(billing_occupants) + 1
        billing_occupants.append(vid)
        
        # Queue spike at 21:35
        spike_time = base + timedelta(minutes=85)
        if abs((now - spike_time).total_seconds()) < 300:
            qd = 8  # spike

        etype = "BILLING_QUEUE_JOIN" if qd > 1 else "ZONE_ENTER"
        events.append(ev(etype, vid, "CAM_5", zone="BILLING", queue=qd,
                         conf=random.uniform(0.80,0.96), seq=seq)); seq+=1
        
        dwell_s = random.randint(60, 240)
        now += timedelta(seconds=dwell_s)
        
        # 75% convert, 25% abandon
        if random.random() < 0.75:
            buyers += 1
            events.append(ev("ZONE_EXIT", vid, "CAM_5", zone="BILLING", dwell=dwell_s*1000,
                             conf=random.uniform(0.80,0.96), seq=seq)); seq+=1
        else:
            events.append(ev("BILLING_QUEUE_ABANDON", vid, "CAM_5", zone="BILLING",
                             dwell=dwell_s*1000, conf=random.uniform(0.80,0.96), seq=seq)); seq+=1
        billing_occupants = [v for v in billing_occupants if v != vid]

    # EXIT
    now += timedelta(seconds=random.randint(5, 30))
    events.append(ev("EXIT", vid, "CAM_3", conf=random.uniform(0.80,0.99), seq=seq))

# ── 2 re-entries ─────────────────────────────────────────────────────────────
for i in range(2):
    now = base + timedelta(minutes=random.uniform(90, 115))
    vid = f"VIS_reentry{i+1:02d}"
    events.append(ev("ENTRY",   vid, "CAM_3", conf=0.91, seq=1))
    now += timedelta(minutes=5)
    events.append(ev("EXIT",    vid, "CAM_3", conf=0.88, seq=2))
    now += timedelta(minutes=8)
    events.append(ev("REENTRY", vid, "CAM_3", conf=0.87, seq=3))

# ── Batch ingest in chunks of 100 ────────────────────────────────────────────
print(f"Generated {len(events)} synthetic events")
chunk = 100
for i in range(0, len(events), chunk):
    batch = events[i:i+chunk]
    r = post(batch)
    total_ingested += r["ingested"]
    print(f"  Batch {i//chunk+1}: +{r['ingested']} ingested | dups={r['duplicates']} | errs={len(r['errors'])}")

print(f"\nTotal ingested: {total_ingested}")
print(f"Simulated: 47 customers, {buyers} buyers, 3 staff, 2 re-entries")

# ── Print live metrics ────────────────────────────────────────────────────────
r = urllib.request.urlopen(f"{API}/stores/{STORE}/metrics")
m = json.loads(r.read())
print(f"\n── Live Metrics ──────────────────────────")
print(f"  Unique visitors : {m['unique_visitors']}")
print(f"  Conversion rate : {m['conversion_rate']*100:.1f}%")
print(f"  Queue depth     : {m['current_queue_depth']}")
print(f"  Abandonment rate: {m['abandonment_rate']*100:.1f}%")

r2 = urllib.request.urlopen(f"{API}/stores/{STORE}/funnel")
f = json.loads(r2.read())
print(f"\n── Funnel ────────────────────────────────")
for stage in f["funnel"]:
    bar = "█" * int(stage["count"] / max(s["count"] for s in f["funnel"]) * 20)
    print(f"  {stage['stage']:16s} {bar:20s} {stage['count']:3d}  (-{stage['drop_off_pct']}%)")

r3 = urllib.request.urlopen(f"{API}/stores/{STORE}/anomalies")
a = json.loads(r3.read())
print(f"\n── Anomalies ({len(a['anomalies'])}) ─────────────────────────────")
for anm in a["anomalies"]:
    print(f"  [{anm['severity']:8s}] {anm['anomaly_type']}: {anm['detail'][:60]}")
