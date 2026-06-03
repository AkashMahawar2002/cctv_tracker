"""
pos_correlator.py — Correlates visitor billing-zone sessions with POS transactions
to determine conversion and detect queue abandonment.

Logic:
  A visitor in the BILLING zone whose exit falls within [-5 min, +1 min] of
  any POS transaction timestamp is considered CONVERTED.
  Otherwise → BILLING_QUEUE_ABANDON.
"""
from __future__ import annotations
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional


CONVERSION_WINDOW_BEFORE = timedelta(minutes=5)
CONVERSION_WINDOW_AFTER  = timedelta(minutes=1)


def _parse_ts(ts_str: str) -> Optional[datetime]:
    """Parse ISO-8601 UTC timestamp string."""
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(ts_str, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


class POSCorrelator:
    """Loads POS transaction data and answers conversion queries."""

    def __init__(self, pos_csv_path: str):
        self._transactions: list[datetime] = []
        path = Path(pos_csv_path)
        if path.exists():
            with open(path, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    ts = _parse_ts(row.get("timestamp", ""))
                    if ts:
                        self._transactions.append(ts)
            self._transactions.sort()

    def was_converted(self, billing_exit_time: datetime, store_id: str = "STORE_BLR_002") -> bool:
        """
        Return True if any POS transaction falls in
        [billing_exit_time - 5min, billing_exit_time + 1min].
        """
        lo = billing_exit_time - CONVERSION_WINDOW_BEFORE
        hi = billing_exit_time + CONVERSION_WINDOW_AFTER
        for ts in self._transactions:
            if lo <= ts <= hi:
                return True
            if ts > hi:
                break
        return False

    def transaction_count(self) -> int:
        return len(self._transactions)
