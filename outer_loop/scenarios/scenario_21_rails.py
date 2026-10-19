"""
Scenario 21 (Level 7, Gate 0): the operational rails, proven by tripping
them. Real git projects, real worktrees, real LangGraph runs, a fake
`opencode` stand-in (as in scenarios 5 and 10); no LLM, no network except a
throwaway local HTTP server standing in for Langfuse.

  [1]  PAUSE refuses new runs, drafts, audits, background jobs and harness
       spawns; no worktree is created; resuming admits again.
  [2]  Run lock: a second run on the same project is refused LOCKED before
       any worktree/branch exists; a promoted run frees the lock.
  [3]  WIP cap: with cap 2, a third project's run is refused WIP_CAP.
  [4]  Dedup: a restart within the minimum interval is refused DEDUP.
  [5]  Circuit breaker: 3 consecutive harness failures open it; start_run
       is refused BREAKER_OPEN; a half-open attempt that fails re-opens it;
       reset_breaker and a promotion close it.
  [6]  Daily budget: runs/day cap refuses the next run DAILY_BUDGET.
  [7]  Timeouts: run_with_deadline kills the whole process group on
       timeout; terminate_process_group escalates SIGTERM -> SIGKILL for a
       process that ignores SIGTERM; stop_live_artifact uses it.
  [8]  Per-run wall clock: drive_run_to_outcome stops with rail=WALLCLOCK,
       releases the lock and feeds the breaker.
  [9]  Stale locks do not block; touch_run keeps a lock alive.
  [10] snapshot(): NO_ACTION with reason codes vs ELIGIBLE.
  [11] Data routing: restricted/internal projects cannot spawn an agent on
       a may-train free model.
  [12] Sandbox: resource-limit, network and ReadWritePaths unit arguments;
       scrub_env (unit arguments only -- systemd is not reachable here).
  [13] Evidence gate: OUTER_LOOP_VERIFY_MAKE_TEST=1 makes a failing
       `make test` fail the precondition; off by default.
  [14] Langfuse score posting against a local fake server.

Run:  python -m outer_loop.scenarios.scenario_21_rails
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .. import (
    backlog_graph, data_routing, git_ops, graph as graph_mod, harness_supervisor, nodes, observability,
    northstar_graph, rails, sandbox,
)

_FAKE_PROMPTFOO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, sys
    out_path = sys.argv[sys.argv.index("-o") + 1]
    json.dump({"results": {"results": [
        {"vars": {"persona_id": "persona-1", "criterion_id": "ac-1"}, "provider": {"id": "fake"},
         "gradingResult": {"pass": True, "score": 1, "reason": "fake promptfoo: ok"}}]}}, open(out_path, "w"))
    """
)

_FAKE_OPENCODE = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys, subprocess
    def _arg(n): return sys.argv[sys.argv.index(n) + 1]
    agent, worktree = _arg("--agent"), _arg("--dir")
    if agent == "inner-loop-auto" and os.environ.get("S21_BLOCKED") == "1":
        report = {"status": "blocked", "inner_loop_gate_status": "failed", "commit_sha": None,
                  "summary": "fake: blocked", "test_passed": None}
    elif agent == "inner-loop-auto":
        open(f"{worktree}/Makefile", "w").write("install:\\n\\t@true\\nrun:\\n\\t@true\\ntest:\\n\\t@true\\nready:\\n\\t@true\\nstop:\\n\\t@true\\n")
        open(f"{worktree}/AGENTS.md", "w").write("# fake\\n")
        subprocess.run(["git", "add", "Makefile", "AGENTS.md"], cwd=worktree, check=True)
        subprocess.run(["git", "-c", "user.email=x@x", "-c", "user.name=x", "commit", "--allow-empty", "-m", "fake work"], cwd=worktree, check=True)
        report = {"status": "done", "inner_loop_gate_status": "passed", "commit_sha": "x", "summary": "ok", "test_passed": True}
    else:
        report = {"source_commit": "deadbeef", "criteria": [], "unresolved": []}
    print(json.dumps({"type": "message", "text": "```json\\n" + json.dumps(report) + "\\n```"}))
    """
)


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _expect_refusal(code: str, fn, *a, **kw) -> rails.RailsRefusal:
    try:
        fn(*a, **kw)
    except rails.RailsRefusal as exc:
        _check(exc.code == code, f"expected {code}, got {exc.code}: {exc}")
        return exc
    raise AssertionError(f"expected RailsRefusal({code}), call succeeded")


def _seed(base: Path, pid: str, n_entries: int = 6) -> Path:
    git_ops.init_project(base, pid)
    ws = base / "workspace" / pid
    for i in range(1, n_entries + 1):
        entry = {
            "task_spec_id": f"task-{i}", "objective_summary": f"fixture {i}",
            "acceptance_criteria": [{"id": "ac-1", "persona_id": "persona-1", "statement": "does the thing", "classification": "structural"}],
            "confidence": "high", "created_at": "2026-01-01T00:00:00+00:00",
        }
        git_ops.write_and_commit_outer_loop_files(ws, {f"backlog/task-{i}.json": git_ops.dump_json(entry)}, message=f"seed {i}")
    return ws


def _start(graph, base, pid, n, task=None):
    return graph_mod.start_run(
        graph, project_id=pid, run_number=n, base_dir=base, task_spec_id=task or f"task-{n}", enable_evaluation_plan=True
    )


def main() -> int:
    print(f"\n{'=' * 72}\nGate 0 rails, proven by tripping them\n{'=' * 72}")
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario21-"))
    fake_bin = tmp / "fakebin"
    fake_bin.mkdir()
    for name, body in (("opencode", _FAKE_OPENCODE), ("promptfoo", _FAKE_PROMPTFOO)):
        p = fake_bin / name
        p.write_text(body)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    os.environ["PATH"] = f"{fake_bin}:{os.environ['PATH']}"
    os.environ["OUTER_LOOP_SANDBOX_DISABLED"] = "1"
    os.environ.pop("OUTER_LOOP_RAILS_DISABLED", None)  # scenarios/__init__ sets it; this one tests the rails
    os.environ["OUTER_LOOP_RUN_MIN_INTERVAL_S"] = "0"
    os.environ["OUTER_LOOP_RUNS_PER_DAY"] = "0"
    for k in ("OUTER_LOOP_WIP_CAP", "OUTER_LOOP_BREAKER_THRESHOLD", "OUTER_LOOP_RUN_WALLCLOCK_S", "OUTER_LOOP_RUN_LOCK_TTL_S"):
        os.environ.pop(k, None)
    base = tmp / "home"
    base.mkdir()
    try:
        graph = graph_mod.build_graph(graph_mod.build_checkpointer(str(base / "checkpoints.db")))
        _seed(base, "alpha")

        # ---------------------------------------------------------------- [1]
        print("[1] PAUSE refuses everything new ...")
        rails.pause(base, "scenario 21 test")
        _check(rails.is_paused(base), "PAUSE not created")
        exc = _expect_refusal("PAUSED", _start, graph, base, "alpha", 1)
        _check(not (base / "worktrees" / "alpha" / "run-1").exists(), "worktree created despite PAUSE")
        _check(rails.get_lock(base, "alpha") is None, "lock taken despite PAUSE")
        bg = backlog_graph.build_backlog_graph(backlog_graph.build_backlog_checkpointer(str(base / "backlog.db")))
        _expect_refusal("PAUSED", backlog_graph.start_backlog_draft, bg, project_id="alpha", base_dir=base)
        ng = northstar_graph.build_northstar_graph(northstar_graph.build_northstar_checkpointer(str(base / "northstar.db")))
        _expect_refusal("PAUSED", northstar_graph.start_northstar_audit, ng, project_id="alpha", base_dir=base)
        wt = base / "worktrees" / "alpha" / "elicit-x"
        wt.mkdir(parents=True)
        try:
            harness_supervisor._run_opencode("inner-loop-auto", wt, "t", profile=sandbox.WORKTREE_WRITE, timeout=5)
            raise AssertionError("harness spawn not refused under PAUSE")
        except harness_supervisor.SupervisorError as e:
            _check("PAUSED" in str(e), f"wrong refusal: {e}")
        shutil.rmtree(wt)
        _check(rails.resume(base) and not rails.is_paused(base), "resume failed")
        r1, _ = _start(graph, base, "alpha", 1)
        _check(graph_mod.is_paused(r1), "run 1 should start and pause after resume")
        print("    ok: runs, drafts, audits and harness spawns refused while PAUSE exists; admitted after resume")

        # ---------------------------------------------------------------- [2]
        print("[2] one active run per project ...")
        _expect_refusal("LOCKED", _start, graph, base, "alpha", 2)
        _check(not (base / "worktrees" / "alpha" / "run-2").exists(), "run-2 worktree created despite LOCKED")
        _check(rails.get_lock(base, "alpha")["run_number"] == 1, "lock should still belong to run-1")
        out = harness_supervisor.drive_run_to_outcome(base, "alpha", 1, max_retries=3)
        _check(out["outcome"] == "promoted", f"run 1 should promote: {out}")
        _check(rails.get_lock(base, "alpha") is None, "promotion should free the lock")
        _check(rails.breaker_state(base, "alpha")["consecutive_failures"] == 0, "promotion should close the breaker")
        r2, _ = _start(graph, base, "alpha", 2)
        _check(graph_mod.is_paused(r2), "run 2 should start once the lock is free")
        print("    ok: LOCKED before any worktree exists; terminal node freed the lock")

        # ---------------------------------------------------------------- [3]
        print("[3] WIP cap ...")
        os.environ["OUTER_LOOP_WIP_CAP"] = "2"
        _seed(base, "beta")
        _seed(base, "gamma")
        _start(graph, base, "beta", 1)  # alpha run-2 + beta run-1 = 2 active
        exc = _expect_refusal("WIP_CAP", _start, graph, base, "gamma", 1)
        _check(set(exc.detail["active"]) == {"alpha", "beta"}, f"wrong active set: {exc.detail}")
        os.environ.pop("OUTER_LOOP_WIP_CAP")
        rails.release_run(base, "alpha", outcome="abandoned")
        rails.release_run(base, "beta", outcome="abandoned")
        print("    ok: third project refused WIP_CAP, naming the two active runs")

        # ---------------------------------------------------------------- [4]
        print("[4] dedup ...")
        os.environ["OUTER_LOOP_RUN_MIN_INTERVAL_S"] = "60"
        _expect_refusal("DEDUP", _start, graph, base, "alpha", 3)
        os.environ["OUTER_LOOP_RUN_MIN_INTERVAL_S"] = "0"
        r3, _ = _start(graph, base, "alpha", 3)
        _check(graph_mod.is_paused(r3), "run 3 should start with dedup relaxed")
        print("    ok: a restart inside the minimum interval is refused DEDUP")

        # ---------------------------------------------------------------- [5]
        print("[5] circuit breaker ...")
        rails.reset_breaker(base)
        os.environ["S21_BLOCKED"] = "1"
        for i in range(1, 4):
            out = harness_supervisor.drive_run_to_outcome(base, "alpha", 3, max_retries=3)
            _check(out["status"] == "stopped", f"drive {i} should stop: {out}")
            st = rails.breaker_state(base, "alpha")
            _check(st["consecutive_failures"] == i, f"failure count after drive {i}: {st}")
        os.environ.pop("S21_BLOCKED")
        _check(rails.breaker_state(base, "alpha")["open"], "breaker should be open after 3 failures")
        rails.release_run(base, "alpha", outcome="abandoned")
        _expect_refusal("BREAKER_OPEN", _start, graph, base, "alpha", 4)
        # half-open: cooldown elapsed -> one attempt admitted; its failure re-opens immediately
        bp = rails._breaker_path(base)
        data = json.loads(bp.read_text())
        data["alpha"]["opened_at"] = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat()
        bp.write_text(json.dumps(data))
        st = rails.breaker_state(base, "alpha")
        _check(st["half_open"] and not st["open"], f"expected half-open: {st}")
        rails.admit_run_start(base, "alpha", 99)
        rails.release_run(base, "alpha", outcome="failed", detail="half-open attempt failed")
        _check(rails.breaker_state(base, "alpha")["open"], "failed half-open attempt must re-open the breaker")
        _check(rails.reset_breaker(base, "alpha") == 1, "reset_breaker should clear one")
        r4, _ = _start(graph, base, "alpha", 4)
        _check(graph_mod.is_paused(r4), "run should start after reset")
        out = harness_supervisor.drive_run_to_outcome(base, "alpha", 4, max_retries=3)
        _check(out.get("outcome") == "promoted" and rails.breaker_state(base, "alpha")["consecutive_failures"] == 0, f"{out}")
        print("    ok: opened after 3 failures, refused, half-open re-opens on failure, reset + promotion close it")

        # ---------------------------------------------------------------- [6]
        print("[6] daily budget ...")
        used = rails.budget_state(base)["used"]["runs"]
        os.environ["OUTER_LOOP_RUNS_PER_DAY"] = str(used + 1)
        _start(graph, base, "alpha", 5)
        rails.release_run(base, "alpha", outcome="abandoned")
        _expect_refusal("DAILY_BUDGET", _start, graph, base, "alpha", 6)
        os.environ["OUTER_LOOP_RUNS_PER_DAY"] = "0"
        print("    ok: the run after the budget is spent is refused DAILY_BUDGET")

        # ---------------------------------------------------------------- [7]
        print("[7] timeouts kill the whole process group; SIGTERM escalates to SIGKILL ...")
        marker = tmp / "child.pid"
        t0 = time.monotonic()
        try:
            rails.run_with_deadline(["bash", "-c", f"sleep 300 & echo $! > {marker}; wait"], cwd=tmp, timeout_s=1, grace_s=1)
            raise AssertionError("expected TimeoutExpired")
        except subprocess.TimeoutExpired:
            pass
        _check(time.monotonic() - t0 < 10, "timeout cleanup took too long")
        child = int(marker.read_text())
        time.sleep(0.2)
        try:
            # a zombie (killed, not yet reaped by a container's init) is dead
            alive = Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except (FileNotFoundError, ProcessLookupError):
            alive = False
        _check(not alive, "grandchild `sleep 300` survived the timeout (orphaned)")
        stubborn = subprocess.Popen(["bash", "-c", "trap '' TERM; while true; do sleep 1; done"], start_new_session=True)
        time.sleep(0.3)
        _check(rails.terminate_process_group(stubborn, grace_s=1) == "killed", "TERM-ignoring process should need SIGKILL")
        _check(rails.terminate_process_group(stubborn) == "already-exited", "second call should be a no-op")
        wt = tmp / "ls"
        wt.mkdir()
        (wt / "Makefile").write_text("stop:\n\t@true\nrun:\n\t@true\n")
        stubborn2 = subprocess.Popen(["bash", "-c", "trap '' TERM; while true; do sleep 1; done"], start_new_session=True)
        time.sleep(0.3)
        os.environ["OUTER_LOOP_STOP_GRACE_S"] = "1"
        git_ops.stop_live_artifact(wt, process=stubborn2)
        _check(stubborn2.poll() is not None, "stop_live_artifact left a TERM-ignoring process alive")
        os.environ.pop("OUTER_LOOP_STOP_GRACE_S")
        print("    ok: grandchild killed on timeout; TERM-ignoring process SIGKILLed; stop_live_artifact escalates")

        # ---------------------------------------------------------------- [8]
        print("[8] per-run wall clock ...")
        failures_before = rails.breaker_state(base, "alpha")["consecutive_failures"]
        _start(graph, base, "alpha", 6)
        os.environ["OUTER_LOOP_RUN_WALLCLOCK_S"] = "1"
        time.sleep(1.3)
        out = harness_supervisor.drive_run_to_outcome(base, "alpha", 6, max_retries=3)
        os.environ.pop("OUTER_LOOP_RUN_WALLCLOCK_S")
        _check(out["status"] == "stopped" and out.get("rail") == "WALLCLOCK" and out["attempts"] == 0, f"{out}")
        _check(rails.get_lock(base, "alpha") is None, "wall-clock stop should release the lock")
        _check(rails.breaker_state(base, "alpha")["consecutive_failures"] == failures_before + 1, "timeout should feed the breaker")
        rails.reset_breaker(base)
        print("    ok: drive stopped with rail=WALLCLOCK before any harness call, lock freed, breaker fed")

        # ---------------------------------------------------------------- [9]
        print("[9] stale locks and touch_run ...")
        lp = rails._lock_path(base, "beta")
        old = (datetime.now(timezone.utc) - timedelta(hours=9)).isoformat()
        lp.write_text(json.dumps({"project_id": "beta", "run_number": 7, "started_at": old, "touched_at": old}))
        _check(all(l["project_id"] != "beta" for l in rails.active_locks(base)), "stale lock counted as active")
        _check(any(l["project_id"] == "beta" for l in rails.active_locks(base, include_stale=True)), "stale lock invisible")
        rails.admit_run_start(base, "beta", 8)  # replaces the stale lock without error
        _check(rails.get_lock(base, "beta")["run_number"] == 8, "stale lock not replaced")
        os.environ["OUTER_LOOP_RUN_LOCK_TTL_S"] = "1"
        time.sleep(1.2)
        _check(rails.get_lock(base, "beta") and all(l["project_id"] != "beta" for l in rails.active_locks(base)), "ttl not applied")
        rails.touch_run(base, "beta")
        _check(any(l["project_id"] == "beta" for l in rails.active_locks(base)), "touch_run did not revive the lock")
        os.environ.pop("OUTER_LOOP_RUN_LOCK_TTL_S")
        rails.release_run(base, "beta", outcome="abandoned")
        print("    ok: stale locks are ignored and replaced; touch_run keeps a lock alive")

        # --------------------------------------------------------------- [10]
        print("[10] snapshot ...")
        snap = rails.snapshot(base, write_heartbeat=True)
        _check(snap["decision"] == "ELIGIBLE" and "alpha" in snap["eligible_projects"], f"{snap['decision']} {snap['reasons']}")
        _check((base / ".rails" / "heartbeat.json").exists(), "heartbeat not written")
        rails.pause(base, "snapshot test")
        snap = rails.snapshot(base)
        _check(snap["decision"] == "NO_ACTION" and snap["reasons"] == ["PAUSED"], f"{snap['decision']} {snap['reasons']}")
        _check(snap["projects"]["alpha"]["reasons"] == ["PAUSED"], "per-project reasons missing PAUSED")
        rails.resume(base)
        os.environ["OUTER_LOOP_WIP_CAP"] = "1"
        rails.admit_run_start(base, "alpha", 50)
        snap = rails.snapshot(base)
        _check(snap["decision"] == "NO_ACTION" and "WIP_CAP" in snap["reasons"], f"{snap['decision']} {snap['reasons']}")
        os.environ.pop("OUTER_LOOP_WIP_CAP")
        rails.release_run(base, "alpha", outcome="abandoned")
        _check("_policy" not in rails.snapshot(base)["projects"], "_policy must never appear as a schedulable project")
        print("    ok: NO_ACTION carries stable reason codes; ELIGIBLE lists projects; heartbeat persisted")

        # --------------------------------------------------------------- [11]
        print("[11] data routing ...")
        _check(data_routing.classify_model("opencode/big-pickle") == data_routing.MAY_TRAIN, "big-pickle")
        _check(data_routing.classify_model("nvidia/llama-3.1-free") == data_routing.LOGGED, "nvidia")
        _check(data_routing.check("opencode/big-pickle", "public")[0], "public data may use any model")
        _check(not data_routing.check("opencode/big-pickle", "internal")[0], "internal must refuse may-train")
        _check(data_routing.check("some/unknown-model", "internal")[0], "internal allows unknown models")
        _check(not data_routing.check("some/unknown-model", "restricted")[0], "restricted refuses unknown models")
        os.environ["OUTER_LOOP_ZERO_RETENTION_MODELS"] = "some/unknown-model"
        _check(data_routing.check("some/unknown-model", "restricted")[0], "operator-confirmed model allowed")
        os.environ.pop("OUTER_LOOP_ZERO_RETENTION_MODELS")
        os.environ["OUTER_LOOP_OPENCODE_MODEL"] = "opencode/big-pickle"
        wt = base / "worktrees" / "alpha" / "run-4"
        try:
            harness_supervisor._run_opencode("inner-loop-auto", wt, "t", profile=sandbox.WORKTREE_WRITE, timeout=5)
            raise AssertionError("may-train model not refused for an internal-class project")
        except harness_supervisor.SupervisorError as e:
            _check("may train" in str(e), f"wrong refusal: {e}")
        (base / "workspace" / "alpha" / ".env").write_text("OUTER_LOOP_DATA_CLASS=public\n")
        _check(data_routing.project_data_class(base, "alpha") == "public", "per-project data class")
        os.environ.pop("OUTER_LOOP_OPENCODE_MODEL")
        print("    ok: may-train / logged models refused for internal+restricted projects; per-project class read from .env")

        # --------------------------------------------------------------- [12]
        print("[12] sandbox unit arguments ...")
        os.environ["OUTER_LOOP_SANDBOX_NET_ARTIFACT_RUNTIME"] = "allowlist"
        os.environ["OUTER_LOOP_SANDBOX_NET_ALLOW"] = "10.0.0.0/8, 192.168.1.5"
        os.environ["OUTER_LOOP_SANDBOX_CPU_QUOTA"] = "200%"
        args = sandbox._unit_args(sandbox.ARTIFACT_RUNTIME, tmp, [tmp / "x"], 120)
        joined = " ".join(args)
        for needle in ("MemoryMax=8G", "TasksMax=2048", "CPUQuota=200%", "RuntimeMaxSec=150", "IPAddressDeny=any",
                       "IPAddressAllow=localhost 10.0.0.0/8 192.168.1.5"):
            _check(needle in joined, f"missing {needle!r} in {joined}")
        _check(any(a.startswith("ReadWritePaths=") for a in args) and not any(a.startswith("-p ") for a in args), "ReadWritePaths not split")
        os.environ["OUTER_LOOP_SANDBOX_NET_ALLOW"] = "not a cidr!"
        try:
            sandbox._unit_args(sandbox.ARTIFACT_RUNTIME, tmp, [], None)
            raise AssertionError("bad CIDR accepted")
        except ValueError:
            pass
        for k in ("OUTER_LOOP_SANDBOX_NET_ARTIFACT_RUNTIME", "OUTER_LOOP_SANDBOX_NET_ALLOW", "OUTER_LOOP_SANDBOX_CPU_QUOTA"):
            os.environ.pop(k)
        _check("IPAddressDeny" not in " ".join(sandbox._unit_args(sandbox.WORKTREE_WRITE, tmp, [])), "default must stay open")
        os.environ["OUTER_LOOP_SANDBOX_SCRUB_ENV"] = "1"
        os.environ["OUTER_LOOP_SANDBOX_ENV_ALLOW"] = "KEEP_API_KEY"
        scrubbed = sandbox.scrub_env({"PATH": "/bin", "GITEA_TOKEN": "t", "LANGFUSE_SECRET_KEY": "s", "KEEP_API_KEY": "k", "HOME": "/h"})
        _check(scrubbed == {"PATH": "/bin", "KEEP_API_KEY": "k", "HOME": "/h"}, f"{scrubbed}")
        os.environ.pop("OUTER_LOOP_SANDBOX_SCRUB_ENV")
        _check(sandbox.scrub_env({"GITEA_TOKEN": "t"}) == {"GITEA_TOKEN": "t"}, "scrub must be opt-in")
        print("    ok: limits, network allow-list and split ReadWritePaths generated; scrub_env opt-in (systemd itself not exercised here)")

        # --------------------------------------------------------------- [13]
        print("[13] evidence gate (make test) ...")
        _seed(base, "delta")
        failing_make = "install:\n\t@true\nrun:\n\t@true\ntest:\n\t@echo boom >&2; false\nready:\n\t@true\nstop:\n\t@true\n"
        cfg = {"configurable": {"base_dir": str(base)}}

        def fresh_run(n):
            _start(graph, base, "delta", n)
            st = graph.get_state({"configurable": {"thread_id": f"delta/run-{n}", "base_dir": str(base)}}).values
            w = Path(st["worktree_path"])
            (w / "Makefile").write_text(failing_make)
            (w / "AGENTS.md").write_text("# fake\n")
            git_ops.commit_all(w, "failing test target")
            rails.release_run(base, "delta", outcome="abandoned")
            return {**st, "submission": {"commit_sha": "x"}}, w

        st, wtp = fresh_run(1)
        out = nodes.check_precondition(st, cfg)
        _check(out["precondition_status"] == "passed", f"gate is off by default: {out}")
        os.environ["OUTER_LOOP_VERIFY_MAKE_TEST"] = "1"
        st, wtp = fresh_run(2)
        out = nodes.check_precondition(st, cfg)
        os.environ.pop("OUTER_LOOP_VERIFY_MAKE_TEST")
        _check(out["precondition_status"] == "failed" and "make test failed" in (out.get("precondition_fail_reason") or ""), f"{out}")
        (wtp / "Makefile").write_text("install:\n\t@true\nrun:\n\t@true\ntest:\n\t@sleep 30\nready:\n\t@true\nstop:\n\t@true\n")
        os.environ["OUTER_LOOP_TEST_TIMEOUT_S"] = "1"
        ok, why = git_ops.run_makefile_test(wtp)
        os.environ.pop("OUTER_LOOP_TEST_TIMEOUT_S")
        _check(not ok and "timed out" in why, f"{ok} {why}")
        rails.release_run(base, "delta", outcome="abandoned")
        print("    ok: off by default; failing `make test` fails the precondition; a hung one is killed and reported")

        # --------------------------------------------------------------- [14]
        print("[14] Langfuse score posting ...")
        _check(observability.run_trace_id("alpha/run-1") == observability.run_trace_id("alpha/run-1"), "trace id not stable")
        _check(len(observability.run_trace_id("alpha/run-1")) == 32, "trace id must be 32 hex")
        os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
        _check(observability.post_score({})["skipped"], "must no-op without keys")
        seen: list[dict] = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"id":"s1"}')

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        os.environ.update(LANGFUSE_PUBLIC_KEY="pk", LANGFUSE_SECRET_KEY="sk", LANGFUSE_HOST=f"http://127.0.0.1:{srv.server_port}")
        r = observability.score_run_outcome("alpha", 1, "promoted", "ok")
        observability.score_finding_review("alpha", "audit-1", "ac-1", judge_passed=True, human_passed=None)
        srv.shutdown()
        for k in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"):
            os.environ.pop(k)
        _check(r["ok"] and len(seen) == 3, f"{r} {len(seen)}")
        _check(seen[0]["path"] == "/api/public/scores" and seen[0]["auth"].startswith("Basic "), seen[0])
        _check(seen[0]["body"]["traceId"] == observability.run_trace_id("alpha/run-1") and seen[0]["body"]["name"] == "run_outcome", seen[0])
        _check(seen[2]["body"]["value"] == "unknown", f"unknown verdict must not be coerced: {seen[2]}")
        print("    ok: deterministic trace id; score POSTed with Basic auth; unknown verdict kept as 'unknown'")

        print("PASS: Gate 0 rails")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        return 1
    finally:
        for k in list(os.environ):
            if k.startswith("OUTER_LOOP_") and k not in ("OUTER_LOOP_SANDBOX_DISABLED",):
                os.environ.pop(k, None)
        os.environ["OUTER_LOOP_RAILS_DISABLED"] = "1"  # restore the scenarios/ default for run_all
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
