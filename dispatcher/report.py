"""Campaign summary and CSV export."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Dict, Iterable, List

from dispatcher.recipients import RejectedEntry
from dispatcher.runner import ACCEPTED, FAILED, PENDING, SIMULATED, SKIPPED, UNKNOWN, Snapshot

COLUMNS = ["Email", "Name", "Status", "Reason", "Attempts", "Time (UTC)", "Mode"]


def summarize(snapshot: Snapshot, duplicates: int = 0) -> Dict[str, int]:
    return {
        "Total recipients": len(snapshot.records),
        "Pending": snapshot.count(PENDING),
        SIMULATED if snapshot.dry_run else ACCEPTED: snapshot.count(SIMULATED, ACCEPTED),
        FAILED: snapshot.count(FAILED),
        UNKNOWN: snapshot.count(UNKNOWN),
        SKIPPED: snapshot.count(SKIPPED),
        "Duplicates removed": duplicates,
    }


def safe_cell(value: object) -> str:
    """Stop spreadsheet programs from running a cell as a formula."""
    text = str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _time(value) -> str:
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if value else ""


def rows(snapshot: Snapshot, duplicates: Iterable[RejectedEntry] = ()) -> List[List[str]]:
    mode = "Dry run" if snapshot.dry_run else "Live"
    result = [
        [r.email, r.name, r.status, r.reason, str(r.attempts), _time(r.finished_at), mode] for r in snapshot.records
    ]
    result += [[d.raw, "", "Duplicate", d.reason, "0", "", mode] for d in duplicates]
    return result


def to_csv(snapshot: Snapshot, duplicates: Iterable[RejectedEntry] = ()) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(COLUMNS)
    for row in rows(snapshot, duplicates):
        writer.writerow([safe_cell(cell) for cell in row])
    return output.getvalue().encode("utf-8-sig")
