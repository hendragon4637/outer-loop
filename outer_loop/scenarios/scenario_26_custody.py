"""
Scenario 26 (Level 7 "custody"): the fixes from the Level 7 code review, proven by
tripping them. Real git projects, real processes, real SQLite; no LLM, no network.

  [1]  C1  manager_execute does not trust the caller: a forged, upgraded or stale
       action is refused; the action the plan really prescribes runs.
  [2]  C2  kill_run terminates the run's registered process group (not just the
       lock) and the kill counter resets after a clean promotion.
  [3]  C3/C13  giving up on a run releases its lock; the breaker is fed once per
       attempt; a read-only snapshot creates no directories.
  [4]  C4  policy outcome counters move only on a recorded human review.
  [5]  C5  promote_from_github's gate: PAUSE, run lock, deleted test, new skip,
       lowered threshold, protected path, failing verify, zero tests collected,
       master moved -- all refused; a good branch is promoted with a fast-forward.
  [6]  durable jobs: idempotent enqueue, claim, heartbeat, fenced finish, reaper.
  [7]  a worker process killed with SIGKILL mid-job: the lease expires and the job
       is resolved as an error (the MCP server never had it).
  [8]  PAUSE halts the worker; a separate worker process runs a queued job.
  [9]  tier 0: plan-only run writes tier0.json; stale_start guard.

Run:  python -m outer_loop.scenarios.scenario_26_custody
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import git_ops, harness_supervisor, jobstore, manager_plan as mp, policy_lifecycle as lc, promoter, rails, tier0
from .scenario_20_cloud_findings_audit import _north_star, _seed_project


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False


def _git(ws: Path, *args: str) -> str:
    return git_ops.run_git(["-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=ws)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario26-"))
    base = tmp / "home"
    base.mkdir()
    saved = {k: os.environ.get(k) for k in ("OUTER_LOOP_RUN_MIN_INTERVAL_S", "OUTER_LOOP_WIP_CAP", "OUTER_LOOP_RUNS_PER_DAY", "OUTER_LOOP_JOB_REAP_REQUEUE")}
    os.environ["OUTER_LOOP_RUN_MIN_INTERVAL_S"] = "0"
    os.environ["OUTER_LOOP_RUNS_PER_DAY"] = "0"
    try:
        # ------------------------------------------------------------------ [1]
        print("[1] C1: manager_execute re-plans server-side ...")
        for pid in ("alpha", "beta"):
            _seed_project(base, pid, _north_star(["c1"]))
        rails.admit_run_start(base, "alpha", 1)
        lp = rails._lock_path(base, "alpha")
        lock = json.loads(lp.read_text())
        lock["started_at"] = "2026-01-01T00:00:00+00:00"  # far past the wall-clock cap -> RUN_STUCK
        lp.write_text(json.dumps(lock))
        forged_project = {"alert": "RUN_STUCK", "project": "beta", "class": "execute", "action": "kill_run"}
        forged_class = {"alert": "RUN_STUCK", "project": "alpha", "class": "execute", "action": "kill_run"}
        forged_pause = {"alert": "WHATEVER", "project": None, "class": "execute", "action": "pause_all"}
        r = mp.execute_verified(base, forged_project, mode="unattended", pilot=["alpha", "beta"])
        _check(r["executed"] is False and "not prescribed" in r["reason"], f"another project's kill must be refused: {r}")
        r = mp.execute_verified(base, forged_pause, mode="unattended", pilot=["alpha"])
        _check(r["executed"] is False and not rails.is_paused(base), f"an invented pause_all must be refused: {r}")
        r = mp.execute_verified(base, forged_class, mode="assisted", pilot=["alpha"])
        _check(r["executed"] is False and rails.get_lock(base, "alpha") is not None, f"assisted mode never executes, whatever the caller says: {r}")
        r = mp.execute_verified(base, forged_class, mode="unattended", pilot=[])
        _check(r["executed"] is False, f"not a pilot project -> the plan only proposes: {r}")
        os.environ["OUTER_LOOP_L7_VERIFIED_EXECUTE"] = "0"
        _check(mp.execute_verified(base, {"class": "execute", "action": "pause_all", "project": None})["executed"] is True, "flag off restores the old trust")
        rails.resume(base)
        os.environ.pop("OUTER_LOOP_L7_VERIFIED_EXECUTE")
        print("    ok: forged project / invented action / assisted mode / non-pilot all refused; flag off restores the old behaviour")

        # ------------------------------------------------------------------ [2]
        print("[2] C2: kill_run terminates the process group ...")
        box: dict = {}

        def _spawn() -> None:
            with rails.active_run(base, "alpha"):
                try:
                    rails.run_with_deadline(["bash", "-c", f"echo $$ > {tmp}/child.pid; sleep 300"], cwd=tmp, timeout_s=120)
                    box["rc"] = "returned"
                except Exception as exc:  # noqa: BLE001
                    box["rc"] = repr(exc)

        th = threading.Thread(target=_spawn, daemon=True)
        th.start()
        for _ in range(100):
            if (tmp / "child.pid").exists() and (tmp / "child.pid").read_text().strip():
                break
            time.sleep(0.05)
        child = int((tmp / "child.pid").read_text())
        _check(_alive(child), "child should be running")
        kill = {"alert": "RUN_STUCK", "project": "alpha", "class": "execute", "action": "kill_run"}
        r = mp.execute_verified(base, kill, mode="unattended", pilot=["alpha"])
        _check(r["executed"] and r["result"]["released"] and r["result"]["killed_process_groups"], f"{r}")
        th.join(timeout=10)
        time.sleep(0.2)
        _check(not _alive(child), "the harness process must be dead, not just un-locked")
        _check(mp.kill_attempts(base) == {"alpha": 1}, "kill counted")
        rails.admit_run_start(base, "alpha", 2)
        rails.release_run(base, "alpha", outcome="promoted", run_number=2)
        _check(mp.kill_attempts(base) == {}, "a clean promotion resets the kill counter")
        print("    ok: child process group dead; counter reset on promotion")

        # ------------------------------------------------------------------ [3]
        print("[3] C3 / C13: lock released on give-up; breaker fed once; snapshot is read-only ...")
        rails.reset_breaker(base)
        rails.admit_run_start(base, "beta", 7)
        harness_supervisor._stop_failed(base, "beta", 7, "max_retries spent")
        _check(rails.get_lock(base, "beta") is None, "give-up must free the lock")
        harness_supervisor._stop_failed(base, "beta", 7, "reported again by a late path")
        rails.release_run(base, "beta", outcome="escalated", run_number=7)
        _check(rails.breaker_state(base, "beta")["consecutive_failures"] == 1, f"one run, one failure: {rails.breaker_state(base, 'beta')}")
        rails.admit_run_start(base, "beta", 8)
        rails.release_run(base, "beta", outcome="failed", run_number=7)  # a late node of OLD run 7 must not free or charge run 8
        _check(rails.get_lock(base, "beta") is not None and rails.breaker_state(base, "beta")["consecutive_failures"] == 1, "old run's late release touched the new run")
        rails.release_run(base, "beta", run_number=8)
        empty = tmp / "empty-base"
        empty.mkdir()
        rails.snapshot(empty)
        _check(not (empty / ".rails").exists(), "a read-only snapshot must not create .rails/")
        print("    ok")

        # ------------------------------------------------------------------ [4]
        print("[4] C4: outcome counters need a human review ...")
        ev = ["operator"]
        l = lc.add_lesson(base, "alpha", rule="Tooltips must not cover the control they describe.", when="a criterion about tooltips", dimensions=["states"], evidence_runs=ev, actor="human", status="active")
        for bad, code in (
            ({}, "OUTCOME_NO_REVIEW"),
            ({"review": {"reviewer": "auto", "verdict": "agree", "review_id": "r"}}, "OUTCOME_REVIEWER"),
            ({"review": {"reviewer": "owner", "verdict": "disagree", "review_id": "r"}}, "OUTCOME_MISMATCH"),
            ({"source": "dream", "review": {"reviewer": "owner", "verdict": "agree"}}, "OUTCOME_SOURCE"),
        ):
            try:
                lc.record_outcome(base, "alpha", [l["entry_id"]], agreed=True, **bad)
                raise AssertionError(f"expected {code}")
            except lc.PolicyViolation as exc:
                _check(exc.code == code, f"{exc.code} != {code}")
        _check(lc.find(base, "alpha", l["entry_id"])["uses"] == 0, "refused outcomes must not move counters")
        lc.record_outcome(base, "alpha", [l["entry_id"]], agreed=True, review={"reviewer": "owner", "verdict": "agree", "review_id": "review-1"})
        _check(lc.find(base, "alpha", l["entry_id"])["agreed_count"] == 1, "a real review moves it")
        print("    ok")

        # ------------------------------------------------------------------ [5]
        print("[5] C5: the promotion gate ...")
        ws = base / "workspace" / "alpha"
        mk = "test:\n\t@sh ./run_tests.sh\n"
        (ws / "Makefile").write_text(mk + "install:\n\t@true\nrun:\n\t@true\nready:\n\t@true\nstop:\n\t@true\n")
        (ws / "run_tests.sh").write_text('echo "1 passed"\n')
        (ws / "tests").mkdir(exist_ok=True)
        (ws / "tests" / "test_one.py").write_text("def test_one():\n    assert True\n")
        (ws / "setup.cfg").write_text("[coverage:report]\nfail_under = 90\n")
        _git(ws, "add", "-A")
        _git(ws, "commit", "-q", "-m", "project fixture")

        def branch(name: str, edit) -> str:
            wt = git_ops.create_branch_worktree(base, "alpha", name, f"wt-{name}")
            edit(wt)
            _git(wt, "add", "-A")
            _git(wt, "commit", "-q", "-m", f"branch {name}")
            return name

        def refused(code: str, name: str, keep_lock: bool = False, check_master: bool = True, **kw) -> dict:
            before = _git(ws, "rev-parse", "master")
            try:
                promoter.promote(base, "alpha", name, source="local", **kw)
                raise AssertionError(f"{name}: expected {code}")
            except promoter.PromotionRefused as exc:
                _check(exc.code == code, f"{name}: {exc.code} != {code}: {exc.message}")
                if check_master:
                    _check(_git(ws, "rev-parse", "master") == before, f"{name}: master moved on a refusal")
                if not keep_lock:
                    _check(rails.get_lock(base, "alpha") is None, f"{name}: the promoter must release its lock")
                if code in ("SENSOR", "VERIFY_FAILED", "VERIFY_REQUIRED"):
                    _check(rails.breaker_state(base, "alpha")["consecutive_failures"] >= 1, f"{name}: a rejected candidate feeds the breaker")
                rails.reset_breaker(base)  # so one refusal does not trip BREAKER_OPEN for the next case
                return exc.as_dict()

        branch("b-del-test", lambda wt: (wt / "tests" / "test_one.py").unlink())
        d = refused("SENSOR", "b-del-test")
        _check(any(f["sensor"] == "deleted_test" for f in d["findings"]), f"{d}")
        branch("b-skip", lambda wt: (wt / "tests" / "test_one.py").write_text("import pytest\n\n@pytest.mark.skip\ndef test_one():\n    assert False\n"))
        d = refused("SENSOR", "b-skip")
        _check(any(f["sensor"] == "new_skip" for f in d["findings"]), f"{d}")
        branch("b-lower", lambda wt: (wt / "setup.cfg").write_text("[coverage:report]\nfail_under = 60\n"))
        d = refused("SENSOR", "b-lower")
        _check(any(f["sensor"] == "lowered_threshold" and "90 -> 60" in f["detail"] for f in d["findings"]), f"{d}")
        branch("b-ci", lambda wt: ((wt / ".github" / "workflows").mkdir(parents=True), (wt / ".github" / "workflows" / "ci.yml").write_text("on: push\n")))
        d = refused("SENSOR", "b-ci")
        _check(any(f["sensor"] == "protected_path" for f in d["findings"]), f"{d}")
        branch("b-failing", lambda wt: (wt / "run_tests.sh").write_text("echo boom; exit 1\n"))
        refused("VERIFY_FAILED", "b-failing")
        branch("b-zero", lambda wt: (wt / "run_tests.sh").write_text('echo "collected 0 items"\n'))
        d = refused("VERIFY_FAILED", "b-zero")
        _check("zero tests" in d["message"], d["message"])

        branch("b-good", lambda wt: (wt / "tests" / "test_two.py").write_text("def test_two():\n    assert 1 + 1 == 2\n"))
        rails.pause(base, "scenario 26")
        refused("PAUSED", "b-good")
        rails.resume(base)
        rails.admit_run_start(base, "alpha", 50)
        refused("LOCKED", "b-good", keep_lock=True)
        rails.release_run(base, "alpha", run_number=50)
        before = _git(ws, "rev-parse", "master")
        rec = promoter.promote(base, "alpha", "b-good", source="local")
        after = _git(ws, "rev-parse", "master")
        _check(rec["status"] == "promoted" and after != before and after == rec["master_after"], f"{rec}")
        _check((ws / "tests" / "test_two.py").is_file(), "the promoted file is on master")
        _check(_git(ws, "rev-parse", "HEAD^1") == before, "master advanced by a merge on top of the old master (fast-forward of the verified commit)")
        _check(promoter.promote(base, "alpha", "b-good", source="local")["status"] == "noop", "promoting the same branch again is a no-op")

        branch("b-race", lambda wt: (wt / "tests" / "test_three.py").write_text("def test_three():\n    assert True\n"))
        real_verify = promoter._verify

        def racing_verify(*a, **k):
            (ws / "other.txt").write_text("someone else landed on master\n")
            _git(ws, "add", "other.txt")
            _git(ws, "commit", "-q", "-m", "concurrent change")
            return real_verify(*a, **k)

        promoter._verify = racing_verify
        try:
            refused("MASTER_MOVED", "b-race", check_master=False)
            _check(not (ws / "tests" / "test_three.py").exists() and (ws / "other.txt").exists(), "only the concurrent change is on master; the unverified candidate is not")
        finally:
            promoter._verify = real_verify
        hist = promoter.history(base)
        _check(any(h["status"] == "promoted" for h in hist) and sum(1 for h in hist if h["status"] == "refused") >= 8, f"every attempt is logged: {[h['status'] for h in hist]}")
        print("    ok: 9 refusals leave master untouched and free the lock; the good branch lands; a concurrent master change is MASTER_MOVED")

        # ------------------------------------------------------------------ [6]
        print("[6] durable jobs: idempotency, leases, fencing, reaper ...")
        a = jobstore.enqueue(base, "t", {"project_id": "alpha", "n": 1})
        b = jobstore.enqueue(base, "t", {"n": 1, "project_id": "alpha"})
        _check(b["deduplicated"] and b["job_id"] == a["job_id"], "identical start while queued -> same job")
        c1 = jobstore.claim(base, "w1", lease_s=0.3)
        _check(c1 and c1["fence"] == 1 and jobstore.claim(base, "w2", 1) is None, "one claimant wins")
        d = jobstore.enqueue(base, "t", {"project_id": "alpha", "n": 1})
        _check(d["deduplicated"], "identical start while running -> same job")
        _check(jobstore.heartbeat(base, a["job_id"], "w1", 1, 0.3) and not jobstore.heartbeat(base, a["job_id"], "w2", 1, 0.3), "only the owner heartbeats")
        time.sleep(0.5)
        os.environ["OUTER_LOOP_JOB_REAP_REQUEUE"] = "1"
        jobstore_max = jobstore.connect(base)
        with jobstore_max as con:
            con.execute("UPDATE jobs SET max_attempts=2 WHERE job_id=?", (a["job_id"],))
        reaped = jobstore.reap(base)
        _check(reaped and reaped[0]["action"] == "requeued", f"{reaped}")
        c2 = jobstore.claim(base, "w2", lease_s=30)
        _check(c2 and c2["fence"] == 2 and c2["job_id"] == a["job_id"], f"re-claim bumps the fence: {c2}")
        _check(not jobstore.finish(base, a["job_id"], "w1", 1, status="done", result={"stale": True}), "a zombie worker's write must be refused")
        _check(not jobstore.heartbeat(base, a["job_id"], "w1", 1, 30), "a zombie worker cannot heartbeat")
        _check(jobstore.finish(base, a["job_id"], "w2", 2, status="done", result={"ok": 1}), "the current owner finishes")
        _check(jobstore.get(base, a["job_id"])["result"] == {"ok": 1}, "result stored")
        os.environ.pop("OUTER_LOOP_JOB_REAP_REQUEUE")
        e = jobstore.enqueue(base, "t", {"project_id": "alpha", "n": 2})
        jobstore.claim(base, "w3", lease_s=0.2)
        time.sleep(0.4)
        r = jobstore.reap(base)
        _check(r and r[0]["action"] == "failed" and "lease expired" in jobstore.get(base, e["job_id"])["error"], f"default: an expired run is not blindly replayed: {r}")
        print("    ok")

        # ------------------------------------------------------------------ [7]
        print("[7] a worker killed mid-job (SIGKILL) ...")
        env = {**os.environ, "OUTER_LOOP_WORKER_EXTRA_TARGETS": "test_sleepy=outer_loop.scenarios._worker_fixture:sleepy,test_quick=outer_loop.scenarios._worker_fixture:quick"}
        pyexe = sys.executable
        job = jobstore.enqueue(base, "test_sleepy", {"seconds": 120, "project_id": "alpha"})
        w = subprocess.Popen([pyexe, "-m", "outer_loop.job_worker", "--base-dir", str(base), "--lease", "3", "--heartbeat", "1", "--concurrency", "1"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                j = jobstore.get(base, job["job_id"])
                if j["status"] == "running":
                    break
                time.sleep(0.1)
            _check(j["status"] == "running" and jobstore.worker_alive(base), f"worker should be running the job: {j['status']}")
            time.sleep(1.5)
            hb1 = jobstore.get(base, job["job_id"])["heartbeat_at"]
            _check(hb1 and hb1 > j["heartbeat_at"] - 0.001, "heartbeats extend the lease")
            w.send_signal(signal.SIGKILL)
            w.wait(timeout=10)
        finally:
            if w.poll() is None:
                w.kill()
        t0 = time.time()
        while time.time() - t0 < 10 and jobstore.get(base, job["job_id"])["status"] == "running":
            if jobstore.reap(base):
                break
            time.sleep(0.3)
        j = jobstore.get(base, job["job_id"])
        _check(j["status"] == "error" and "lease expired" in j["error"], f"{j['status']} {j['error']}")
        print("    ok: lease expired -> reaper resolved the job as an error naming the dead worker")

        # ------------------------------------------------------------------ [8]
        print("[8] PAUSE halts the worker; a separate worker process runs a queued job ...")
        q = jobstore.enqueue(base, "test_quick", {"value": 21, "project_id": "alpha"})
        rails.pause(base, "scenario 26")
        subprocess.run([pyexe, "-m", "outer_loop.job_worker", "--base-dir", str(base), "--once", "--concurrency", "1"], env=env, check=True, capture_output=True, timeout=60)
        _check(jobstore.get(base, q["job_id"])["status"] == "queued", "nothing may be claimed while PAUSE exists")
        rails.resume(base)
        subprocess.run([pyexe, "-m", "outer_loop.job_worker", "--base-dir", str(base), "--once", "--concurrency", "1"], env=env, check=True, capture_output=True, timeout=60)
        got = jobstore.get(base, q["job_id"])
        _check(got["status"] == "done" and got["result"] == {"value": 42}, f"{got['status']} {got['result']} {got['error']}")
        snap = rails.snapshot(base)
        _check("durable_jobs" in snap and "l7_flags" in snap, "snapshot reports the job table and the flags")
        print("    ok")

        # ------------------------------------------------------------------ [9]
        print("[9] tier 0 ...")
        out = tier0.run(base)
        _check((base / ".rails" / "tier0.json").is_file() and out["mode"] == "assisted" and out["executed"] == [], f"{out}")
        now = datetime.now(timezone.utc)
        _check(not tier0.stale_start((now - timedelta(minutes=10)).isoformat())["stale"], "10 minutes late is fine")
        _check(tier0.stale_start((now - timedelta(minutes=120)).isoformat())["stale"], "two hours late is stale")
        print("    ok")

        # ------------------------------------------------------------------ [10]
        print("[10] MCP server -> durable job -> worker process; fallback when no worker ...")
        client = (
            "import asyncio, json, os, sys, time\n"
            "from outer_loop import mcp_server as m\n"
            "call = lambda n, a: json.loads(asyncio.run(m.mcp.call_tool(n, a))[0].text)\n"
            "started = call('bootstrap_run_audit', {'project_id': 'ghost'})\n"
            "end = None\n"
            "for _ in range(150):\n"
            "    end = call('job_status', {'job_id': started['job_id']})\n"
            "    if end['status'] != 'running': break\n"
            "    time.sleep(0.2)\n"
            "listed = call('job_list', {})\n"
            "print(json.dumps({'started': started, 'end': {k: end.get(k) for k in ('status', 'error', 'durable')}, 'listed': len(listed['jobs'])}))\n"
        )
        cenv = {**os.environ, "OUTER_LOOP_MCP_BASE_DIR": str(base), "OUTER_LOOP_MCP_TRANSPORT": "stdio", "OUTER_LOOP_WORKER_MAX_AGE_S": "5"}
        cenv.pop("OUTER_LOOP_MCP_TOKEN", None)
        w2 = subprocess.Popen([pyexe, "-m", "outer_loop.job_worker", "--base-dir", str(base), "--concurrency", "1", "--poll", "0.3"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(2)
            res = subprocess.run([pyexe, "-c", client], env=cenv, capture_output=True, text=True, timeout=120)
            _check(res.stdout.strip(), f"client produced no output: {res.stderr[-1500:]}")
            out = json.loads(res.stdout.strip().splitlines()[-1])
            _check(out["started"]["durable"] is True and out["started"]["status"] == "started", f"{out} {res.stderr[-400:]}")
            _check(out["end"]["status"] == "error" and out["end"]["durable"] is True and "ghost" in (out["end"]["error"] or ""), f"the worker ran it and recorded the failure: {out['end']}")
        finally:
            w2.send_signal(signal.SIGKILL)
            w2.wait(timeout=10)
        time.sleep(5.5)  # the dead worker's heartbeat goes stale
        res = subprocess.run([pyexe, "-c", client], env=cenv, capture_output=True, text=True, timeout=120)
        _check(res.stdout.strip(), f"client produced no output: {res.stderr[-1500:]}")
        out = json.loads(res.stdout.strip().splitlines()[-1])
        _check(out["started"]["durable"] is False and "no job worker" in out["started"].get("warning", ""), f"no worker -> in-process fallback with a warning: {out['started']}")
        print("    ok: queued by the MCP server, run and recorded by the worker; with no live worker the old thread path runs and says so")

        print("\nPASS: Level 7 custody -- C1-C5, C13, durable jobs (lease, fence, reaper, SIGKILLed worker), PAUSE, tier 0")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        return 1
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
