"""
Check a real unattended fortnight against the budgets (Level 7 plan: "unattended
runs stay within budget for two weeks").

Reads the daily budget files the rails write (<base>/.rails/budget/YYYY-MM-DD.json)
and the heartbeat, compares them with the limits in force *now* (so run it with the
same environment the schedulers use), prints one row per day and exits 1 if any day
broke a hard limit.

    python -m outer_loop.scripts.fortnight_report --base-dir ~/outer_loop_home [--days 14]

Hard limits: runs/day (charged at admission). Soft limits, reported with a warning:
harness seconds/day and estimated tokens/day (charged when a run ends, so they can
overshoot by roughly WIP_CAP x one run). A day with no file is "no activity", not a
pass for the heartbeat: the heartbeat age is checked separately.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import rails


def report(base_dir: Path, days: int = 14, *, now: datetime | None = None, max_heartbeat_age_h: float = 3.0) -> tuple[list[dict], list[str], list[str]]:
    now = now or datetime.now(timezone.utc)
    cfg = rails.config()
    rows, violations, warnings = [], [], []
    for i in range(days - 1, -1, -1):
        day = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        p = Path(base_dir) / rails.RAILS_DIRNAME / "budget" / f"{day}.json"
        used = json.loads(p.read_text()) if p.is_file() else {}
        runs = int(used.get("runs", 0))
        hs = float(used.get("harness_seconds", 0.0))
        tok = int(used.get("est_tokens", 0))
        row = {"day": day, "runs": runs, "harness_min": round(hs / 60, 1), "est_tokens": tok, "file": p.is_file()}
        if cfg["runs_per_day"] and runs > cfg["runs_per_day"]:
            violations.append(f"{day}: {runs} runs > {int(cfg['runs_per_day'])}/day (HARD limit)")
        if cfg["harness_minutes_per_day"] and hs > cfg["harness_minutes_per_day"] * 60:
            warnings.append(f"{day}: {hs / 60:.0f} harness min > {cfg['harness_minutes_per_day']:g} (soft limit; charged at run end)")
        if cfg["est_tokens_per_day"] and tok > cfg["est_tokens_per_day"]:
            warnings.append(f"{day}: {tok} est tokens > {int(cfg['est_tokens_per_day'])} (soft limit)")
        rows.append(row)
    hb = Path(base_dir) / rails.RAILS_DIRNAME / "heartbeat.json"
    if not hb.is_file():
        violations.append("no heartbeat.json: the heartbeat task has never run")
    else:
        at = rails._parse(json.loads(hb.read_text()).get("at"))
        if at is None or (now - at).total_seconds() > max_heartbeat_age_h * 3600:
            violations.append(f"heartbeat is stale (last {at}); the unattended loop was not being watched")
    return rows, violations, warnings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-dir", type=Path, required=True)
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--max-heartbeat-age-h", type=float, default=3.0)
    a = ap.parse_args(argv)
    rows, violations, warnings = report(a.base_dir, a.days, max_heartbeat_age_h=a.max_heartbeat_age_h)
    print(f"{'day':<12}{'runs':>6}{'harness_min':>13}{'est_tokens':>12}")
    for r in rows:
        print(f"{r['day']:<12}{r['runs']:>6}{r['harness_min']:>13}{r['est_tokens']:>12}{'' if r['file'] else '   (no activity)'}")
    for w in warnings:
        print("warn:", w)
    for v in violations:
        print("VIOLATION:", v)
    print("WITHIN BUDGET" if not violations else "OUT OF BUDGET")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
