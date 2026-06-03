import urllib.request, json

API = "http://localhost:8000"
STORE = "STORE_BLR_002"

r = urllib.request.urlopen(f"{API}/stores/{STORE}/metrics")
m = json.loads(r.read())
print("=== LIVE METRICS ===")
print(f"Unique visitors    : {m['unique_visitors']}")
print(f"Conversion rate    : {m['conversion_rate']*100:.1f}%")
print(f"Current queue depth: {m['current_queue_depth']}")
print(f"Abandonment rate   : {m['abandonment_rate']*100:.1f}%")
print("Top zones by dwell :")
for z in m["avg_dwell_per_zone"][:5]:
    print(f"  {z['zone_id']:16s} avg {z['avg_dwell_ms']/1000:.0f}s  ({z['visitor_count']} visitors)")

r2 = urllib.request.urlopen(f"{API}/stores/{STORE}/funnel")
f = json.loads(r2.read())
print("\n=== CONVERSION FUNNEL ===")
for s in f["funnel"]:
    print(f"{s['stage']:18s} {s['count']:3d}  drop-off: {s['drop_off_pct']}%")

r3 = urllib.request.urlopen(f"{API}/stores/{STORE}/heatmap")
h = json.loads(r3.read())
print(f"\n=== ZONE HEATMAP (confidence: {h['data_confidence']}) ===")
for z in h["zones"]:
    bar = "*" * int(z["visit_frequency"] / 10)
    print(f"{z['zone_id']:16s} freq={z['visit_frequency']:5.1f}  dwell={z['avg_dwell_ms']/1000:.0f}s  {bar}")

r4 = urllib.request.urlopen(f"{API}/stores/{STORE}/anomalies")
a = json.loads(r4.read())
print(f"\n=== ANOMALIES ({len(a['anomalies'])}) ===")
for anm in a["anomalies"]:
    print(f"[{anm['severity']:8s}] {anm['anomaly_type']}: {anm['detail'][:70]}")

r5 = urllib.request.urlopen(f"{API}/health")
hh = json.loads(r5.read())
print(f"\n=== HEALTH ===")
print(f"Status: {hh['status']} | DB: {hh['db_connected']} | Uptime: {hh['uptime_seconds']:.0f}s")
for s in hh["stores"]:
    print(f"  {s['store_id']}: {s['feed_status']} (last: {s['last_event_at']})")
