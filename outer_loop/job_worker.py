"""
Detached job worker (Level 7): runs the long jobs the MCP server enqueues in
``jobstore``. Start it as a systemd user service (``deploy/systemd/``), a
container (``deploy/docker/``) or by hand::

    OUTER_LOOP_BASE_DIR=/opt/.../outer-loop-home python -m outer_loop.job_worker

It survives Claude Desktop restarting the stdio MCP server, because it is not
a child of it. Each job runs under a heartbeat lease; if this process dies the
lease expires and ``jobstore.reap`` (run by every worker loop and by
``tier0``) resolves the job. PAUSE is honoured: while ``<base>/PAUSE`` exists
nothing new is claimed.
"""
from __future__ import annotations

import argparse
import importlib
import logging
import os
import signal
import socket
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Optional

from . import jobstore, rails

log = logging.getLogger("outer_loop.worker")

# tool -> (module, attr, pass_base_dir)
_TARGETS: dict[str, tuple[str, str, bool]] = {
    "run_drive": ("harness_supervisor", "drive_run_to_outcome", True),
    "bootstrap_run_cycle": ("harness_supervisor", "run_bootstrap_cycle", True),
    "bootstrap_run_audit": ("harness_supervisor", "run_audit_only", True),
    "bootstrap_run_from_backlog": ("harness_supervisor", "run_from_backlog_entry", True),
    # these three build graph objects owned by mcp_server, so resolve them from there
    "run_auto_inner_loop": ("mcp_server", "_job_run_inner_loop_auto", False),
    "run_auto_eval_plan": ("mcp_server", "_job_run_eval_plan_auto", False),
    "northstar_audit_auto_eval_plan": ("mcp_server", "_job_northstar_eval_plan_auto", False),
}


def _extra_targets() -> dict[str, str]:
    """``OUTER_LOOP_WORKER_EXTRA_TARGETS="tool=package.module:function,..."`` adds
    targets without a code change (the scenarios use it to run a deliberately
    slow job in a separate worker process)."""
    out = {}
    for part in os.environ.get("OUTER_LOOP_WORKER_EXTRA_TARGETS", "").split(","):
        if "=" in part and ":" in part:
            tool, ref = part.split("=", 1)
            out[tool.strip()] = ref.strip()
    return out


def resolve(tool: str, base_dir: Path) -> Callable[..., Any]:
    # Durable jobs created before retirement must remain readable, but their
    # legacy executors can never be resumed, even in observe mode.
    if tool == "raib_vnext_preprocess":
        from functools import partial
        from .raib_preprocess_vnext import execute_job
        return partial(execute_job, base_dir=base_dir)
    if tool == "executor_vnext_run":
        # Explicit allowlisted native Claude backend; retired targets remain disabled.
        from functools import partial
        from .executor_vnext import execute_job
        return partial(execute_job, base_dir=base_dir)
    if tool in _TARGETS:
        from .runtime_guardrails import RuntimeGuardViolation
        raise RuntimeGuardViolation(
            f"Retired legacy-agent job {tool!r} cannot be executed; "
            "use approved client/manual factory stages instead"
        )
    from .runtime_guardrails import reject_unsafe_extra_target
    reject_unsafe_extra_target(_extra_targets(), tool)
    extra = _extra_targets().get(tool)
    if extra:
        mod_name, attr = extra.split(":", 1)
        return getattr(importlib.import_module(mod_name), attr)
    if tool not in _TARGETS:
        raise KeyError(f"worker has no target for tool {tool!r}")
    mod_name, attr, _ = _TARGETS[tool]
    if mod_name == "mcp_server":
        # mcp_server reads its config from the environment at import time
        os.environ.setdefault("OUTER_LOOP_MCP_BASE_DIR", str(base_dir))
        os.environ.setdefault("OUTER_LOOP_MCP_TRANSPORT", "stdio")
    mod = importlib.import_module(f"outer_loop.{mod_name}")
    return getattr(mod, attr)


def run_one(base_dir: Path, job: dict[str, Any], owner: str, *, lease_s: float, heartbeat_s: float) -> str:
    """Execute a claimed job under a heartbeat. Returns 'done' | 'error' | 'lost'."""
    job_id, fence = job["job_id"], job["fence"]
    stop = threading.Event()
    lost = threading.Event()

    def beat() -> None:
        while not stop.wait(heartbeat_s):
            try:
                if not jobstore.heartbeat(base_dir, job_id, owner, fence, lease_s):
                    lost.set()
                    return
                jobstore.write_worker_heartbeat(base_dir, owner, job_id=job_id)
            except Exception:  # noqa: BLE001 -- a transient DB error must not kill the heartbeat thread
                log.exception("heartbeat failed for %s", job_id)

    t = threading.Thread(target=beat, daemon=True, name=f"hb-{job_id}")
    t.start()
    status, result, error = "done", None, None
    try:
        fn = resolve(job["tool"], base_dir)
        kwargs = dict(job["args"])
        if job["tool"] in _TARGETS and (_TARGETS[job["tool"]][2] or "base_dir" in kwargs):
            kwargs["base_dir"] = Path(kwargs.get("base_dir") or base_dir)
        with rails.active_run(base_dir, job.get("project_id") or kwargs.get("project_id") or ""):
            result = fn(**kwargs)
    except Exception as exc:  # noqa: BLE001 -- same reasoning as mcp_server._run_job: nobody awaits this
        status, error = "error", f"{type(exc).__name__}: {exc}"
        log.error("job %s failed: %s\n%s", job_id, error, traceback.format_exc())
    finally:
        stop.set()
        t.join(timeout=2)
    if lost.is_set():
        log.error("job %s lost its lease while running; result discarded", job_id)
        return "lost"
    ok = jobstore.finish(base_dir, job_id, owner, fence, status=status, result=result, error=error)
    return status if ok else "lost"


def loop(
    base_dir: Path, *, poll_s: float = 2.0, lease_s: float = 90.0, heartbeat_s: float = 20.0, once: bool = False,
    stop: Optional[threading.Event] = None, worker_id: Optional[str] = None,
) -> int:
    """Claim and run jobs until ``stop`` is set (or, with ``once``, until the
    queue is empty). Returns the number of jobs handled."""
    stop = stop or threading.Event()
    owner = worker_id or f"{socket.gethostname()}:{os.getpid()}:{threading.get_ident() % 10_000}"
    handled = 0
    while not stop.is_set():
        jobstore.write_worker_heartbeat(base_dir, owner, state="idle")
        for r in jobstore.reap(base_dir):
            log.warning("reaped %s", r)
        if rails.is_paused(base_dir):
            if once:
                break
            stop.wait(poll_s)
            continue
        job = jobstore.claim(base_dir, owner, lease_s)
        if job is None:
            if once:
                break
            stop.wait(poll_s)
            continue
        log.info("running %s (%s) fence=%s", job["job_id"], job["tool"], job["fence"])
        jobstore.write_worker_heartbeat(base_dir, owner, state="running", job_id=job["job_id"])
        outcome = run_one(base_dir, job, owner, lease_s=lease_s, heartbeat_s=heartbeat_s)
        log.info("finished %s -> %s", job["job_id"], outcome)
        handled += 1
    return handled


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base-dir", default=os.environ.get("OUTER_LOOP_BASE_DIR") or os.environ.get("OUTER_LOOP_MCP_BASE_DIR"))
    ap.add_argument("--poll", type=float, default=float(os.environ.get("OUTER_LOOP_WORKER_POLL_S", "2")))
    ap.add_argument("--lease", type=float, default=float(os.environ.get("OUTER_LOOP_JOB_LEASE_S", "90")))
    ap.add_argument("--heartbeat", type=float, default=float(os.environ.get("OUTER_LOOP_JOB_HEARTBEAT_S", "20")))
    ap.add_argument("--concurrency", type=int, default=int(os.environ.get("OUTER_LOOP_WORKER_CONCURRENCY", "2")))
    ap.add_argument("--once", action="store_true", help="drain the queue and exit")
    a = ap.parse_args(argv)
    if not a.base_dir:
        ap.error("--base-dir or OUTER_LOOP_BASE_DIR is required")
    base_dir = Path(a.base_dir).resolve()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    threads = [
        threading.Thread(
            target=loop, kwargs=dict(base_dir=base_dir, poll_s=a.poll, lease_s=a.lease, heartbeat_s=a.heartbeat, once=a.once, stop=stop,
                                     worker_id=f"{socket.gethostname()}:{os.getpid()}:w{i}"), name=f"worker-{i}")
        for i in range(max(1, a.concurrency))
    ]
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        time.sleep(0.5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
