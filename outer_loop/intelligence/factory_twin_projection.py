"""Read-only event projection for the React Factory Digital Twin.

Historical data only. FIES never changes. Never assert live agent status.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .factory_performance import clean_events, parse_ts

SCHEMA = "factory-twin/1"
STATIONS = ("intake", "principal", "builder", "evaluator", "gate", "fies", "learning", "delivery")
PREFIXES = (
    ("intake.", "intake"), ("project.", "intake"),
    ("principal.", "principal"), ("inner_loop.", "builder"),
    ("evaluation.", "evaluator"), ("evaluator.", "evaluator"),
    ("outer_loop.", "evaluator"), ("promotion.", "gate"),
    ("approval.", "gate"), ("fies.", "fies"),
    ("real_project_learning.", "learning"), ("learning.", "learning"),
    ("artifact.", "delivery"), ("delivery.", "delivery"),
)
MAX_EVENTS = 1200


def classify(name: str):
    if not isinstance(name, str) or not name or len(name) > 96:
        return None
    if not all(ch.isascii() and (ch.isalnum() or ch in "._-") for ch in name):
        return None
    return next((station for prefix, station in PREFIXES if name.startswith(prefix)), None)


def project(rows: list[dict], *, generated_at: str | None = None) -> dict:
    verified, dropped = clean_events(rows)
    events = []
    unknown = 0
    for row in verified:
        station = classify(row.get("event_type"))
        utc = parse_ts(row.get("occurred_at"))
        if not station or utc is None:
            unknown += 1
            continue
        events.append({
            "at": utc.isoformat().replace("+00:00", "Z"),
            "station": station,
            "type": row["event_type"],
            "ref": hashlib.sha256(str(row.get("event_id", "")).encode()).hexdigest()[:16],
        })
    events.sort(key=lambda event: (event["at"], event["ref"], event["type"]))
    return {
        "schema": SCHEMA, "mode": "historical_replay",
        "generated_at": generated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": "verified_read_only_FIES_snapshot",
        "counts": {
            "input": dropped.get("input_events", len(rows)),
            "verified": dropped.get("used_events", len(verified)),
            "mapped": len(events), "unmapped_or_invalid": unknown,
            "shown": min(MAX_EVENTS, len(events)),
            "omitted_by_cap": max(0, len(events) - MAX_EVENTS),
        },
        "integrity_drops": {k: v for k, v in sorted(dropped.items()) if k not in ("input_events", "used_events") and v},
        "stations": list(STATIONS),
        "events": events[-MAX_EVENTS:],
        "limitations": ["Not live telemetry", "Visual station mapping is a metaphor", "No independent proof of factory self-improvement"],
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="Read-only factory-twin snapshot generator")
    p.add_argument("--db", required=True, type=Path, help="Approved private, read-only FIES SQLite snapshot")
    p.add_argument("--out", required=True, type=Path, help="New private JSON file; overwrite forbidden")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    con = sqlite3.connect(f"file:{args.db.resolve()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(row) for row in con.execute("SELECT * FROM events")]
    finally:
        con.close()
    data = project(rows)
    if args.dry_run:
        print(json.dumps(data["counts"], sort_keys=True))
        return 0
    if args.out.exists():
        raise FileExistsError("Refusing to overwrite existing output")
    if not args.out.parent.is_dir() or args.out.parent.is_symlink():
        raise ValueError("Output parent must be a preexisting trusted directory")
    with args.out.open("x", encoding="utf-8") as fd:
        json.dump(data, fd, sort_keys=True, allow_nan=False, indent=2)
    args.out.chmod(0o600)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
