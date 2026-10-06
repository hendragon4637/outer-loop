"""
Scenario 15: mcp_server.py's background job registry -- the fire-and-
forget/poll pattern added to work around a hard ~60s response-window
ceiling confirmed live on the bridge this server is reached through (see
that section's own module-level comment in mcp_server.py for the full
story). Nothing here touches harness_supervisor.py or cli.py -- both are
untouched by this change, and every scenario that already exercises them
(5, 10, 14) is unaffected. This scenario is the first (and, as of this
writing, only) one that imports and exercises mcp_server.py itself.

Covers, for real (an actual FastMCP server instance, actual background
threads, actual files on disk under a temp base_dir -- nothing mocked
except the job *targets* themselves, which are plain Python functions
with a controllable delay/outcome, not harness_supervisor calls -- the
whole point of this scenario is the registry mechanics, not opencode):

  [1] _start_job() against a function that takes a moment: job_status
      (called through the real MCP call_tool path, not the bare Python
      function) reports "running" while it's in flight, then "done" with
      the exact result once it finishes -- and a matching
      jobs/<job_id>.json lands on disk with that same result.
  [2] _start_job() against a function that raises: job_status reports
      "error" with the exception's type and message, never a result, and
      the exception never propagates out of the background thread (the
      whole reason _run_job catches broad Exception, not just
      SupervisorError -- see its own comment).
  [3] job_list() (through the real MCP call_tool path): both jobs from
      [1]/[2] appear, newest first, as lightweight summaries -- no
      result/error payload in the list itself.
  [4] _cleanup_old_jobs(): a job whose finished_at is manually backdated
      past _JOB_RETENTION is evicted from both the in-memory registry and
      disk on the next _start_job call, while a genuinely-recent finished
      job (from [1]) is left alone.
  [5] _load_jobs_from_disk()'s restart handling: a job file written
      directly to disk with status "running" (standing in for a job that
      was genuinely still in flight when a previous server process died)
      gets re-marked "error" -- with an explanation, not silently
      dropped or left looking like it's still working -- both in the
      in-memory cache and in the file itself, the next time this
      function runs (i.e. what happens on this server's next start).
  [6] End-to-end through an actual converted tool: bootstrap_run_audit,
      called through the real MCP call_tool path against a project that
      doesn't exist, returns {"job_id", "status": "started"} immediately
      (not the ValueError a synchronous call would have raised) -- and
      job_status on that job_id eventually reports "error" with
      "no such project" in the message, proving the whole call_tool ->
      @_tool() thread-hop -> _start_job -> background thread ->
      job_status chain works for a real registered tool, not just the
      bare registry helpers exercised in [1]-[5].

Run:  python -m outer_loop.scenarios.scenario_15_mcp_job_registry
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _call(mcp, name: str, args: dict) -> dict:
    """asyncio.run(mcp.call_tool(...)) + unwrap the single TextContent
    block's JSON, the same shape a real MCP client gets back."""
    result = asyncio.run(mcp.call_tool(name, args))
    return json.loads(result[0].text)


def main() -> int:
    print(f"\n{'=' * 72}\nmcp_server.py background job registry\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario15-"))
    os.environ["OUTER_LOOP_MCP_BASE_DIR"] = str(tmp)
    os.environ["OUTER_LOOP_MCP_TRANSPORT"] = "stdio"  # no token needed
    os.environ.pop("OUTER_LOOP_MCP_TOKEN", None)

    # Imported here, after the env vars above are set -- _build_config()
    # runs at import time and reads them.
    from .. import mcp_server as m

    try:
        print("[1] a job that takes a moment: running -> done, real result, real file on disk ...")

        def _slow_ok(marker: str) -> dict:
            time.sleep(1.5)
            return {"marker": marker, "answer": 42}

        job1 = m._start_job("test_slow_ok", _slow_ok, marker="hello")
        job1_id = job1["job_id"]
        if job1["status"] != "started":
            print(f"    FAIL: expected _start_job to report 'started', got {job1}")
            return 1

        status_while_running = _call(m.mcp, "job_status", {"job_id": job1_id})
        if status_while_running["status"] != "running":
            print(f"    FAIL: expected 'running' immediately after starting, got {status_while_running}")
            return 1

        deadline = time.time() + 10
        final1 = None
        while time.time() < deadline:
            final1 = _call(m.mcp, "job_status", {"job_id": job1_id})
            if final1["status"] != "running":
                break
            time.sleep(0.3)
        if final1 is None or final1["status"] != "done" or final1["result"] != {"marker": "hello", "answer": 42}:
            print(f"    FAIL: expected status 'done' with the real result, got {final1}")
            return 1
        on_disk = json.loads((tmp / "jobs" / f"{job1_id}.json").read_text())
        if on_disk["result"] != {"marker": "hello", "answer": 42} or on_disk["status"] != "done":
            print(f"    FAIL: expected the persisted file to match, got {on_disk}")
            return 1
        print(f"    ok: job {job1_id} went running -> done with the real result, persisted to disk")

        print("[2] a job that raises: error captured, never propagates, no result ...")

        def _boom() -> dict:
            time.sleep(0.3)
            raise ValueError("scenario 15 deliberate failure")

        job2 = m._start_job("test_boom", _boom)
        job2_id = job2["job_id"]
        deadline = time.time() + 10
        final2 = None
        while time.time() < deadline:
            final2 = _call(m.mcp, "job_status", {"job_id": job2_id})
            if final2["status"] != "running":
                break
            time.sleep(0.3)
        if final2 is None or final2["status"] != "error" or "scenario 15 deliberate failure" not in (final2["error"] or ""):
            print(f"    FAIL: expected status 'error' mentioning the real exception, got {final2}")
            return 1
        if final2["result"] is not None:
            print(f"    FAIL: expected result to stay None on an error, got {final2['result']}")
            return 1
        print(f"    ok: job {job2_id} went running -> error ({final2['error']!r}), no result, nothing propagated")

        print("[3] job_list(): both jobs present, newest first, summary shape only ...")
        listing = _call(m.mcp, "job_list", {})
        ids_in_order = [j["job_id"] for j in listing["jobs"]]
        if ids_in_order[:2] != [job2_id, job1_id]:
            print(f"    FAIL: expected [{job2_id}, {job1_id}] newest-first, got {ids_in_order}")
            return 1
        if "result" in listing["jobs"][0] or "error" in listing["jobs"][0]:
            print(f"    FAIL: expected job_list entries to omit result/error, got {listing['jobs'][0]}")
            return 1
        print(f"    ok: job_list shows both, newest first, lightweight summaries only")

        print("[4] _cleanup_old_jobs(): a stale finished job is evicted, a recent one is kept ...")
        stale_id = "stale0000001"
        stale_record = {
            "job_id": stale_id, "tool": "test_stale", "args": {}, "status": "done",
            "result": {"ok": True}, "error": None,
            "started_at": m._now_iso(),
            "finished_at": (datetime.now(timezone.utc) - m._JOB_RETENTION - timedelta(days=1)).isoformat(),
        }
        with m._jobs_lock:
            m._jobs[stale_id] = stale_record
            m._write_job(stale_record)
        if not (tmp / "jobs" / f"{stale_id}.json").exists():
            print("    FAIL: setup problem -- stale job file wasn't even written")
            return 1
        m._cleanup_old_jobs()
        if stale_id in m._jobs or (tmp / "jobs" / f"{stale_id}.json").exists():
            print(f"    FAIL: expected the stale job to be evicted from memory and disk")
            return 1
        if job1_id not in m._jobs or not (tmp / "jobs" / f"{job1_id}.json").exists():
            print(f"    FAIL: expected the genuinely-recent job {job1_id} to survive cleanup")
            return 1
        print(f"    ok: stale job {stale_id} evicted (memory + disk), recent job {job1_id} untouched")

        print("[5] _load_jobs_from_disk(): a 'running' file from a dead process is re-marked 'error' ...")
        orphan_id = "orphan000001"
        orphan_record = {
            "job_id": orphan_id, "tool": "test_orphan", "args": {}, "status": "running",
            "result": None, "error": None, "started_at": m._now_iso(), "finished_at": None,
        }
        (tmp / "jobs" / f"{orphan_id}.json").write_text(json.dumps(orphan_record))
        m._load_jobs_from_disk()
        reloaded_mem = m._jobs.get(orphan_id)
        reloaded_disk = json.loads((tmp / "jobs" / f"{orphan_id}.json").read_text())
        for label, rec in (("memory", reloaded_mem), ("disk", reloaded_disk)):
            if rec is None or rec["status"] != "error" or "restarted" not in (rec["error"] or ""):
                print(f"    FAIL: expected the orphaned 'running' job re-marked 'error' in {label}, got {rec}")
                return 1
        print(f"    ok: orphaned 'running' job {orphan_id} re-marked 'error' in both memory and disk, "
              f"not left looking alive")

        print("[6] end-to-end through a real converted tool (bootstrap_run_audit) ...")
        start = time.time()
        job6 = _call(m.mcp, "bootstrap_run_audit", {"project_id": "scenario15-no-such-project", "timeout": 5})
        elapsed = time.time() - start
        if "job_id" not in job6 or job6.get("status") != "started":
            print(f"    FAIL: expected {{'job_id', 'status': 'started'}} immediately, got {job6}")
            return 1
        if elapsed > 5:
            print(f"    FAIL: expected the tool call itself to return almost immediately, took {elapsed:.1f}s")
            return 1
        job6_id = job6["job_id"]
        deadline = time.time() + 10
        final6 = None
        while time.time() < deadline:
            final6 = _call(m.mcp, "job_status", {"job_id": job6_id})
            if final6["status"] != "running":
                break
            time.sleep(0.3)
        if final6 is None or final6["status"] != "error" or "no such project" not in (final6["error"] or ""):
            print(f"    FAIL: expected status 'error' mentioning the missing project, got {final6}")
            return 1
        print(f"    ok: bootstrap_run_audit returned a job_id in {elapsed:.2f}s (not a blocking ValueError), "
              f"job_status resolved to the real error: {final6['error']!r}")

        print("PASS: mcp_server.py background job registry")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        os.environ.pop("OUTER_LOOP_MCP_BASE_DIR", None)
        os.environ.pop("OUTER_LOOP_MCP_TRANSPORT", None)


if __name__ == "__main__":
    sys.exit(main())
