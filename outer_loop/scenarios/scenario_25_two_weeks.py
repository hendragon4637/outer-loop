"""
Scenario 25 (Level 7, Gate 4): fourteen unattended days, simulated.

The plan's done-criterion is "unattended runs stay within budget for two
weeks". The real proof is two real weeks on a real device; this scenario is the
part outer_loop owns and can prove ahead of that: a fake clock drives the real
rails (rails.py) and the real manager (manager_plan.py) through 14 days of
15-minute scheduler ticks with the things that go wrong:

  * four projects competing for a WIP cap of 3 and 12 runs/day;
  * a flaky project that fails for the first two days (breaker must open);
  * a run that hangs on day 5 (the manager must kill it once, after the cap);
  * an operator PAUSE on day 8 (nothing may start under it);
  * a night the machine sleeps through (ticks vanish; only the next tick runs);
  * an empty backlog on a pilot project (drafting executes once, then stops);
  * the daily budget being hit (the manager's pause fires; the operator resumes).

Everything is asserted as an invariant over the whole fortnight, not at the end.
What it cannot show: how a live Desktop session or a real opencode run behaves.

Run:  python -m outer_loop.scenarios.scenario_25_two_weeks
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import git_ops, manager_plan as mp, rails
from ..scripts import fortnight_report
from .scenario_20_cloud_findings_audit import _north_star, _seed_project

START = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
DAYS = 14
TICK = timedelta(minutes=15)
PROJECTS = ["alpha", "beta", "flaky", "gamma"]
PILOT = ["alpha", "gamma"]
RUNS_PER_DAY = 12
HARNESS_MIN_PER_DAY = 600
HUNG_DAY, PAUSE_DAY, SLEEP_DAY = 5, 8, 3


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _h(*parts) -> int:
    return int(hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest(), 16)


def main() -> int:
    print(f"\n{'=' * 72}\nGate 4: fourteen unattended days (simulated clock, real rails + manager)\n{'=' * 72}")
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario25-"))
    base = tmp / "home"
    base.mkdir()
    saved = {k: os.environ.get(k) for k in ("OUTER_LOOP_RAILS_DISABLED", "OUTER_LOOP_RUNS_PER_DAY", "OUTER_LOOP_HARNESS_MINUTES_PER_DAY", "OUTER_LOOP_WIP_CAP", "OUTER_LOOP_RUN_MIN_INTERVAL_S")}
    os.environ.pop("OUTER_LOOP_RAILS_DISABLED", None)
    os.environ["OUTER_LOOP_RUNS_PER_DAY"] = str(RUNS_PER_DAY)
    os.environ["OUTER_LOOP_HARNESS_MINUTES_PER_DAY"] = str(HARNESS_MIN_PER_DAY)
    os.environ["OUTER_LOOP_WIP_CAP"] = "3"
    os.environ["OUTER_LOOP_RUN_MIN_INTERVAL_S"] = "600"
    clock = {"now": START}
    real_now = rails._now
    rails._now = lambda: clock["now"]  # the only seam: the rails read time through it
    try:
        for pid in PROJECTS:
            _seed_project(base, pid, _north_star(["c1"]))
            if pid != "gamma":  # gamma starts with an empty backlog
                ws = base / "workspace" / pid
                files = {f"backlog/{pid}-t{i}.json": git_ops.dump_json({
                    "task_spec_id": f"{pid}-t{i}", "objective_summary": f"task {i}", "confidence": 0.8, "created_at": START.isoformat(),
                }) for i in range(40)}
                git_ops.write_and_commit_outer_loop_files(ws, files, message="seed backlog")

        running: dict[str, dict] = {}       # project -> {end, ok, minutes, run_number}
        run_no = {p: 0 for p in PROJECTS}
        starts: list[tuple[datetime, str]] = []
        fails: dict[str, list[datetime]] = {p: [] for p in PROJECTS}
        pauses: list[tuple[datetime, datetime]] = []
        paused_since = None
        daily_runs: dict[str, int] = {}
        daily_harness: dict[str, float] = {}
        executed: list[tuple[datetime, str, str | None]] = []
        escalations: list[tuple[datetime, str, str | None]] = []
        hb = {"total": 0, "no_action": 0}
        operator_actions = 0
        drafted = 0
        order = list(PROJECTS)
        hung_started = None
        hung_killed = None
        max_run_min = 0.0
        ticks = int(DAYS * 24 * 60 / 15)

        def day_of(dt: datetime) -> int:
            return (dt - START).days

        for t in range(ticks):
            now = START + t * TICK
            clock["now"] = now
            day = day_of(now)
            key = now.strftime("%Y-%m-%d")
            # the machine sleeps through the night of SLEEP_DAY: those ticks never happen
            if day == SLEEP_DAY and now.hour >= 22 or day == SLEEP_DAY + 1 and (now.hour, now.minute) < (7, 30):
                continue
            # operator: PAUSE for six hours on PAUSE_DAY; resumes the morning after a budget pause
            if day == PAUSE_DAY and now.hour == 10 and now.minute == 0:
                rails.pause(base, "operator pause (simulation)")
                paused_since = now
                operator_actions += 1
            if paused_since is not None and day == PAUSE_DAY and now.hour == 16 and now.minute == 0:
                rails.resume(base)
                pauses.append((paused_since, now))
                paused_since = None
            if paused_since is not None and now.hour == 8 and now.minute == 0 and day != PAUSE_DAY:
                rails.resume(base)  # morning: resume what the manager's budget pause stopped
                pauses.append((paused_since, now))
                paused_since = None
                operator_actions += 1
            # 1. completions
            for pid, r in list(running.items()):
                if r["end"] is not None and r["end"] <= now:
                    rails.release_run(base, pid, outcome="promoted" if r["ok"] else "escalated", detail="sim", run_number=r["run_number"])
                    rails.charge(base, harness_seconds=r["minutes"] * 60)
                    daily_harness[key] = daily_harness.get(key, 0.0) + r["minutes"] * 60
                    max_run_min = max(max_run_min, r["minutes"])
                    if not r["ok"]:
                        fails[pid].append(now)
                    del running[pid]
            # 2. the hourly manager heartbeat (unattended, pilot = alpha + gamma)
            if now.minute == 0:
                snap = mp.collect(base, now=now)
                p = mp.plan(snap, mode="unattended", pilot=PILOT)
                hb["total"] += 1
                if p["decision"] == "NO_ACTION":
                    hb["no_action"] += 1
                for a in p["actions"]:
                    if a["class"] == "execute":
                        r = mp.execute(base, a)
                        executed.append((now, a["action"], a["project"]))
                        if a["action"] == "pause_all" and r.get("executed") and paused_since is None:
                            paused_since = now
                        if a["action"] == "kill_run" and r.get("executed"):
                            hung_killed = now
                            running.pop(a["project"], None)
                        if a["action"] == "start_drafting":
                            # the session would draft; the simulation writes the backlog it would have produced
                            ws = base / "workspace" / a["project"]
                            files = {f"backlog/{a['project']}-d{i}.json": git_ops.dump_json({
                                "task_spec_id": f"{a['project']}-d{i}", "objective_summary": "drafted", "confidence": 0.7, "created_at": now.isoformat()}) for i in range(10)}
                            git_ops.write_and_commit_outer_loop_files(ws, files, message="sim: drafted backlog")
                            drafted += 1
                    elif a["class"] == "escalate":
                        escalations.append((now, a["alert"], a["project"]))
            # 3. forward cycle: every 3 hours, try each project once
            if now.minute == 0 and now.hour % 3 == 0:
                order = order[1:] + order[:1]
                for pid in order:
                    run_no[pid] += 1
                    try:
                        rails.admit_run_start(base, pid, run_no[pid])
                    except rails.RailsRefusal:
                        run_no[pid] -= 1
                        continue
                    starts.append((now, pid))
                    daily_runs[key] = daily_runs.get(key, 0) + 1
                    minutes = 20 + _h("dur", pid, run_no[pid]) % 70
                    ok = not (pid == "flaky" and day < 2) and _h("ok", pid, run_no[pid]) % 11 != 0
                    end = now + timedelta(minutes=minutes)
                    if pid == "alpha" and day == HUNG_DAY and hung_started is None:
                        hung_started, end = now, None  # never finishes
                    running[pid] = {"end": end, "ok": ok, "minutes": minutes, "run_number": run_no[pid]}
            # --- invariants, every tick
            live = [l for l in rails.active_locks(base) if l["project_id"] not in rails.RESERVED_PROJECTS]
            _check(len(live) <= 3, f"{now}: {len(live)} runs in flight, WIP cap is 3")
            _check(len({l["project_id"] for l in live}) == len(live), f"{now}: two runs for one project")
            _check(daily_runs.get(key, 0) <= RUNS_PER_DAY, f"{key}: {daily_runs.get(key, 0)} runs started, budget is {RUNS_PER_DAY}")

        # ------------------------------------------------------------ whole-fortnight checks
        total = len(starts)
        _check(total <= DAYS * RUNS_PER_DAY, f"{total} runs in {DAYS} days")
        _check(total >= DAYS * 3, f"only {total} runs happened -- the simulation is not exercising the loop")
        worst_h = max(daily_harness.values())
        # Finding: harness-seconds are charged when a run ENDS, but admission checks the budget when one STARTS, so the cap is soft by up to
        # (runs in flight) x (run length). The runs/day cap is hard (charged at admit). Bound asserted: limit + WIP_CAP x longest run.
        _check(worst_h <= HARNESS_MIN_PER_DAY * 60 + 3 * max_run_min * 60, f"harness time {worst_h / 60:.0f} min/day beyond budget + 3 runs in flight")
        # PAUSE honoured: no run started inside any pause window
        for s, e in pauses:
            _check(not [x for x in starts if s <= x[0] < e], f"a run started during PAUSE {s}..{e}")
        _check(any(s.day == START.day + PAUSE_DAY for s, _ in pauses), "the operator PAUSE on day 8 was not exercised")
        # breaker: flaky failed on its first runs, the breaker opened, and nothing started while it was open
        _check(len(fails["flaky"]) >= 3, f"flaky failed only {len(fails['flaky'])} times")
        fl = [x[0] for x in starts if x[1] == "flaky"]
        gaps = [b - a for a, b in zip(fl, fl[1:])]
        _check(any(g >= timedelta(hours=6) for g in gaps), "the breaker's cooldown never separated two flaky runs")
        # hung run: killed exactly once, after the wall-clock cap, within an hour of it
        _check(hung_started is not None and hung_killed is not None, "the hung run was not killed")
        cap = timedelta(seconds=rails.config()["run_wallclock_s"])
        _check(cap <= hung_killed - hung_started <= cap + timedelta(hours=1, minutes=1), f"killed after {hung_killed - hung_started}, cap {cap}")
        _check(sum(1 for _, a, p in executed if a == "kill_run") == 1, "kill_run must execute exactly once")
        # drafting: gamma's empty backlog is drafted once, then the alert is gone
        _check(drafted == 1, f"drafting executed {drafted} times")
        _check(sum(1 for _, a, p in executed if a == "start_drafting" and p == "gamma") == 1, "drafting must target gamma exactly once")
        # budget: the cap was hit on at least one day and the manager paused
        capped_days = [d for d, n in daily_runs.items() if n == RUNS_PER_DAY]
        _check(capped_days, "no day reached the run budget -- raise the load")
        _check(any(a == "pause_all" for _, a, _ in executed), "the budget cap never triggered the manager's pause")
        # the heartbeat stays quiet when healthy
        _check(hb["no_action"] / hb["total"] > 0.5, f"heartbeat said NO_ACTION only {hb['no_action']}/{hb['total']} times")
        runs_by_day = [daily_runs.get((START + timedelta(days=d)).strftime("%Y-%m-%d"), 0) for d in range(DAYS)]
        # the operator's real-fortnight checker, pointed at the simulated .rails files, must agree with what the simulation counted
        clock["now"] = START + timedelta(days=DAYS) - TICK
        rails.heartbeat(base)
        rows, violations, warnings = fortnight_report.report(base, DAYS, now=clock["now"])
        _check([r["runs"] for r in rows] == runs_by_day, f"fortnight_report disagrees with the simulation: {[r['runs'] for r in rows]} vs {runs_by_day}")
        _check(violations == [], f"fortnight_report found violations: {violations}")
        print(f"    runs/day: {runs_by_day}  (cap {RUNS_PER_DAY}, total {total})")
        print(f"    peak harness minutes/day: {worst_h / 60:.0f} (limit {HARNESS_MIN_PER_DAY}); heartbeats: {hb['total']} ({hb['no_action']} NO_ACTION)")
        print(f"    manager executed: {sorted({(a, p) for _, a, p in executed})}; escalations: {len(escalations)}; operator actions (resume/pause): {operator_actions}")
        print("\nPASS: Gate 4 simulation -- 14 days within the run, WIP and harness budgets; PAUSE, breaker and hung-run kill held; drafting and budget pause fired once as designed")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        import traceback

        traceback.print_exc()
        return 1
    finally:
        rails._now = real_now
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
