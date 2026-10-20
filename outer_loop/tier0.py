"""
Tier 0 of the manager: the check that needs no model (Level 7).

Run it from a timer outside Claude (``deploy/systemd/outer-loop-tier0.timer``): a
sleeping Claude Desktop skips scheduled tasks, but a systemd timer on the device
does not. It costs no quota and decides whether a model session is worth waking:

    python -m outer_loop.tier0 --base-dir <base> [--execute --pilot proj1,proj2]

What it does, in order -- reap expired job leases, snapshot every rail (writing the
heartbeat the digest reads), plan the alert catalogue (plan-only unless
``--execute``), and write ``<base>/.rails/tier0.json`` with ``needs_model`` (True
when something is left that only a model session can handle: proposals,
escalations, delegated actions). With ``--execute`` the allowlisted, idempotent
``execute`` actions the plan prescribes *right now* run (re-planned server-side, see
``manager_plan.execute_verified``), for pilot projects only.

``stale_start`` is the guard a scheduled model session calls first: a run that
begins more than ``max_late_s`` (default 90 min) after it was scheduled -- a Desktop
that slept through its slot and woke up late -- exits instead of acting on a
snapshot that no longer describes the moment it was planned for.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import jobstore, manager_plan, rails


def stale_start(scheduled_for: str, *, now: Optional[datetime] = None, max_late_s: float = 90 * 60) -> dict[str, Any]:
    """``scheduled_for`` is an ISO timestamp (the slot the run was meant for)."""
    now = now or datetime.now(timezone.utc)
    t = datetime.fromisoformat(scheduled_for)
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    late = (now - t).total_seconds()
    return {"stale": late > max_late_s, "late_s": round(late), "max_late_s": max_late_s}


def run(base_dir: Path, *, execute: bool = False, pilot: Optional[list[str]] = None) -> dict[str, Any]:
    base_dir = Path(base_dir)
    reaped = jobstore.reap(base_dir)
    snap = rails.heartbeat(base_dir)
    mode = "unattended" if execute else "assisted"
    msnap = manager_plan.collect(base_dir)
    planned = manager_plan.plan(msnap, mode=mode, pilot=pilot or [])
    executed, left = [], []
    for a in planned["actions"]:
        if execute and a["class"] == "execute":
            res = manager_plan.execute_verified(base_dir, a, mode="unattended", pilot=pilot or [])
            executed.append({"alert": a["alert"], "project": a["project"], "action": a["action"], "result": res})
            if res.get("delegated"):
                left.append(a)
        else:
            left.append(a)
    out = {
        "at": datetime.now(timezone.utc).isoformat(), "rails_decision": snap["decision"], "rails_reasons": snap["reasons"],
        "reaped_jobs": reaped, "durable_jobs": snap.get("durable_jobs"), "plan_decision": planned["decision"],
        "executed": executed, "left_for_model": [{"alert": a["alert"], "project": a["project"], "class": a["class"], "action": a["action"]} for a in left],
        "needs_model": bool(left), "mode": mode,
    }
    p = rails.rails_dir(base_dir, create=True) / "tier0.json"
    p.write_text(json.dumps(out, indent=2, default=str))
    return out


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base-dir", default=os.environ.get("OUTER_LOOP_BASE_DIR") or os.environ.get("OUTER_LOOP_MCP_BASE_DIR"))
    ap.add_argument("--execute", action="store_true", help="run allowlisted execute actions (pilot projects only)")
    ap.add_argument("--pilot", default="", help="comma-separated pilot project ids")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--stale-start", metavar="ISO", help="print whether a run scheduled for ISO is too late to act, and exit 3 if so")
    a = ap.parse_args(argv)
    if a.stale_start:
        r = stale_start(a.stale_start)
        print(json.dumps(r))
        return 3 if r["stale"] else 0
    if not a.base_dir:
        ap.error("--base-dir or OUTER_LOOP_BASE_DIR is required")
    out = run(Path(a.base_dir), execute=a.execute, pilot=[p for p in a.pilot.split(",") if p])
    if a.json:
        print(json.dumps(out, indent=2, default=str))
    else:
        print(f"tier0 {out['at']}: rails={out['rails_decision']} {out['rails_reasons']} plan={out['plan_decision']} "
              f"executed={len(out['executed'])} reaped={len(out['reaped_jobs'])} needs_model={out['needs_model']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
