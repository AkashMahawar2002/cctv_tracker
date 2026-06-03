"""
replay.py — Simulated real-time event ingestion for Live Dashboard demo.
Replays events.jsonl into the API with realistic time delays.

Usage:
    python replay.py --events data/events.jsonl --speed 10 --batch-size 5
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests


def _parse_ts(ts_str: str) -> Optional[float]:
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(ts_str, fmt).timestamp()
        except ValueError:
            pass
    return None


def replay(events_path: str, api_url: str, speed: float = 10.0, batch_size: int = 10):
    events = []
    with open(events_path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    pass

    if not events:
        print("No events to replay.")
        return

    # Sort by timestamp
    events.sort(key=lambda e: e.get("timestamp", ""))
    print(f"\n{'='*50}")
    print(f"  Replaying {len(events)} events at {speed}x speed")
    print(f"  Endpoint: {api_url}/events/ingest")
    print(f"  Batch size: {batch_size}")
    print(f"{'='*50}\n")

    first_ts = _parse_ts(events[0]["timestamp"])
    replay_start = time.time()
    ingested_total = 0

    # Process in batches with timing
    i = 0
    while i < len(events):
        batch = events[i:i + batch_size]
        i += batch_size

        # Calculate delay based on first event in batch
        if batch and first_ts:
            event_ts = _parse_ts(batch[0]["timestamp"]) or first_ts
            event_offset = (event_ts - first_ts) / speed
            wall_offset = time.time() - replay_start
            sleep_time = event_offset - wall_offset
            if sleep_time > 0:
                time.sleep(sleep_time)

        try:
            r = requests.post(
                f"{api_url}/events/ingest",
                json=batch,
                timeout=5,
            )
            if r.status_code == 200:
                result = r.json()
                ingested_total += result.get("ingested", 0)
                ts_display = batch[0].get("timestamp", "")[-8:-1] if batch else ""
                print(f"  [{ts_display}] Batch {i//batch_size}: "
                      f"+{result.get('ingested',0)} ingested | "
                      f"total={ingested_total} | "
                      f"dup={result.get('duplicates',0)}")
            else:
                print(f"  [ERROR] HTTP {r.status_code}: {r.text[:100]}")
        except requests.RequestException as e:
            print(f"  [ERROR] {e}")

    print(f"\n✓ Replay complete — {ingested_total} events ingested")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Replay events.jsonl into Store Intelligence API")
    parser.add_argument("--events",     required=True, help="Path to events.jsonl")
    parser.add_argument("--api",        default="http://localhost:8000", help="API base URL")
    parser.add_argument("--speed",      type=float, default=10.0, help="Playback speed multiplier")
    parser.add_argument("--batch-size", type=int,   default=10,   help="Events per POST request")
    args = parser.parse_args()

    replay(args.events, args.api, args.speed, args.batch_size)
