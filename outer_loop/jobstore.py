"""
Durable job table (Level 7, "decouple long jobs from the MCP server").

Before: ``mcp_server._start_job`` ran a long job (a bootstrap cycle, a drive,
an inner-loop harness run -- minutes to hours) as a daemon thread *inside* the
stdio MCP process that Claude Desktop spawns over SSH. Whenever Desktop
restarted that process, every job died with it and its record was re-marked
"error" on the next start.

Now the MCP server only **enqueues** here and reads status; a separate worker
process (``python -m outer_loop.job_worker``, a systemd user service or a
container) claims and runs the jobs. This module is stdlib-only SQLite in WAL
mode, so every process on the box sees the same state.

Custody model
-------------
* **Lease.** A worker claims a job by setting ``lease_owner`` and
  ``lease_expires_at``; it must ``heartbeat`` (default every 20 s, lease 90 s)
  to extend it. WIP is simply the count of *unexpired* leases.
* **Fencing token.** Each claim increments ``fence``. ``heartbeat`` and
  ``finish`` only succeed for the current ``(owner, fence)``, so a worker that
  was presumed dead and then wakes up cannot overwrite the state of a job that
  was reaped or re-claimed.
* **Reaper.** ``reap`` turns expired leases into ``error`` (default: a run is
  not safe to replay blindly) or back into ``queued`` when
  ``OUTER_LOOP_JOB_REAP_REQUEUE=1`` and attempts remain.
* **Idempotent starts.** ``enqueue`` derives a key from ``(tool, args)``; while
  an identical job is queued or running a second ``enqueue`` returns that job
  (``deduplicated=True``) instead of starting a duplicate -- which is what a
  retried or doubly-spawned MCP call would otherwise do.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

DB_NAME = "jobs.sqlite3"
WORKER_FILE = "worker.heartbeat"  # not *.json: mcp_server globs jobs/*.json for legacy job records

#: tools that run on the worker when one is alive (everything ``_start_job`` serves)
DURABLE_TOOLS = (
    "executor_vnext_run",
    "raib_vnext_preprocess",
    "northstar_audit_auto_eval_plan",
    "run_auto_inner_loop",
    "run_auto_eval_plan",
    "run_drive",
    "bootstrap_run_cycle",
    "bootstrap_run_audit",
    "bootstrap_run_from_backlog",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY,
  tool TEXT NOT NULL,
  args_json TEXT NOT NULL,
  idem_key TEXT NOT NULL,
  project_id TEXT,
  status TEXT NOT NULL,              -- queued | running | done | error
  result_json TEXT,
  error TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 1,
  fence INTEGER NOT NULL DEFAULT 0,
  lease_owner TEXT,
  lease_expires_at REAL,
  heartbeat_at REAL,
  created_at REAL NOT NULL,
  started_at REAL,
  finished_at REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_active_idem ON jobs(idem_key) WHERE status IN ('queued','running');
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status, created_at);
"""


def _now() -> float:
    return time.time()


def _iso(ts: Optional[float]) -> Optional[str]:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def db_path(base_dir: Path) -> Path:
    return Path(base_dir) / "jobs" / DB_NAME


@contextlib.contextmanager
def connect(base_dir: Path, *, create: bool = True) -> Iterator[sqlite3.Connection]:
    p = db_path(base_dir)
    if create:
        p.parent.mkdir(parents=True, exist_ok=True)
    elif not p.is_file():
        raise FileNotFoundError(str(p))
    con = sqlite3.connect(str(p), timeout=15, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=15000")
        if create:
            con.executescript(_SCHEMA)
        yield con
    finally:
        con.close()


def _row(r: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    if r is None:
        return None
    d = dict(r)
    d["args"] = json.loads(d.pop("args_json") or "{}")
    rj = d.pop("result_json")
    d["result"] = json.loads(rj) if rj else None
    for k in ("created_at", "started_at", "finished_at", "heartbeat_at", "lease_expires_at"):
        d[k + "_iso"] = _iso(d.get(k))
    return d


def idem_key(tool: str, args: dict[str, Any]) -> str:
    blob = json.dumps(args, sort_keys=True, default=str)
    return f"{tool}:{hashlib.sha256(blob.encode()).hexdigest()[:20]}"


# ---------------------------------------------------------------------------
# producer side (the MCP server)
# ---------------------------------------------------------------------------

def enqueue(
    base_dir: Path, tool: str, args: dict[str, Any], *, key: Optional[str] = None, max_attempts: Optional[int] = None
) -> dict[str, Any]:
    """Queue a job, or return the identical queued/running one
    (``deduplicated`` True)."""
    key = key or idem_key(tool, args)
    if max_attempts is None:
        max_attempts = int(os.environ.get("OUTER_LOOP_JOB_MAX_ATTEMPTS", "1") or 1)
    job_id = uuid.uuid4().hex[:12]
    with connect(base_dir) as con:
        try:
            con.execute(
                "INSERT INTO jobs(job_id, tool, args_json, idem_key, project_id, status, max_attempts, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (job_id, tool, json.dumps(args, default=str), key, str(args.get("project_id") or "") or None, "queued", max_attempts, _now()),
            )
        except sqlite3.IntegrityError:
            existing = _row(con.execute("SELECT * FROM jobs WHERE idem_key=? AND status IN ('queued','running')", (key,)).fetchone())
            if existing is not None:
                existing["deduplicated"] = True
                return existing
            raise
        rec = _row(con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())
    rec["deduplicated"] = False  # type: ignore[index]
    return rec  # type: ignore[return-value]


def get(base_dir: Path, job_id: str) -> Optional[dict[str, Any]]:
    try:
        with connect(base_dir, create=False) as con:
            return _row(con.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())
    except FileNotFoundError:
        return None


def list_jobs(base_dir: Path, limit: int = 200) -> list[dict[str, Any]]:
    try:
        with connect(base_dir, create=False) as con:
            rows = con.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    except FileNotFoundError:
        return []
    return [_row(r) for r in rows]  # type: ignore[misc]


# ---------------------------------------------------------------------------
# consumer side (the worker)
# ---------------------------------------------------------------------------

def claim(base_dir: Path, owner: str, lease_s: float) -> Optional[dict[str, Any]]:
    """Atomically take the oldest queued job. Returns it (with its new
    ``fence``) or None."""
    now = _now()
    with connect(base_dir) as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            r = con.execute("SELECT job_id FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if r is None:
                con.execute("COMMIT")
                return None
            con.execute(
                "UPDATE jobs SET status='running', lease_owner=?, lease_expires_at=?, heartbeat_at=?, fence=fence+1, attempts=attempts+1, "
                "started_at=COALESCE(started_at, ?) WHERE job_id=?",
                (owner, now + lease_s, now, now, r["job_id"]),
            )
            rec = _row(con.execute("SELECT * FROM jobs WHERE job_id=?", (r["job_id"],)).fetchone())
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    return rec


def heartbeat(base_dir: Path, job_id: str, owner: str, fence: int, lease_s: float) -> bool:
    """Extend the lease. False means the lease was lost (reaped / re-claimed):
    the worker must stop and discard its result."""
    now = _now()
    with connect(base_dir) as con:
        cur = con.execute(
            "UPDATE jobs SET lease_expires_at=?, heartbeat_at=? WHERE job_id=? AND status='running' AND lease_owner=? AND fence=?",
            (now + lease_s, now, job_id, owner, fence),
        )
        return cur.rowcount == 1


def finish(
    base_dir: Path, job_id: str, owner: str, fence: int, *, status: str, result: Any = None, error: Optional[str] = None
) -> bool:
    """Record the outcome. Fenced: a stale worker's write is refused (False)."""
    if status not in ("done", "error"):
        raise ValueError("status must be done or error")
    with connect(base_dir) as con:
        cur = con.execute(
            "UPDATE jobs SET status=?, result_json=?, error=?, finished_at=?, lease_owner=NULL, lease_expires_at=NULL "
            "WHERE job_id=? AND status='running' AND lease_owner=? AND fence=?",
            (status, json.dumps(result, default=str) if result is not None else None, error, _now(), job_id, owner, fence),
        )
        return cur.rowcount == 1


def reap(base_dir: Path, *, now: Optional[float] = None) -> list[dict[str, Any]]:
    """Resolve every running job whose lease has expired. Returns what changed."""
    now = _now() if now is None else now
    requeue = os.environ.get("OUTER_LOOP_JOB_REAP_REQUEUE", "0") == "1"
    changed: list[dict[str, Any]] = []
    try:
        con_cm = connect(base_dir, create=False)
        con = con_cm.__enter__()
    except FileNotFoundError:
        return []
    try:
        con.execute("BEGIN IMMEDIATE")
        rows = con.execute("SELECT * FROM jobs WHERE status='running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?", (now,)).fetchall()
        for r in rows:
            if requeue and r["attempts"] < r["max_attempts"]:
                con.execute("UPDATE jobs SET status='queued', lease_owner=NULL, lease_expires_at=NULL WHERE job_id=?", (r["job_id"],))
                changed.append({"job_id": r["job_id"], "tool": r["tool"], "action": "requeued", "attempts": r["attempts"]})
            else:
                msg = (
                    f"lease expired: worker {r['lease_owner']} stopped heartbeating at {_iso(r['heartbeat_at'])} "
                    "(worker or host went away mid-run); the job's real outcome is unknown -- check run_status / "
                    "northstar_audit_status before retrying"
                )
                con.execute(
                    "UPDATE jobs SET status='error', error=?, finished_at=?, lease_owner=NULL, lease_expires_at=NULL WHERE job_id=?",
                    (msg, now, r["job_id"]),
                )
                changed.append({"job_id": r["job_id"], "tool": r["tool"], "action": "failed", "project": r["project_id"]})
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con_cm.__exit__(None, None, None)
    return changed


def cleanup(base_dir: Path, older_than_s: float = 7 * 86400) -> int:
    try:
        with connect(base_dir, create=False) as con:
            cur = con.execute("DELETE FROM jobs WHERE status IN ('done','error') AND finished_at < ?", (_now() - older_than_s,))
            return cur.rowcount
    except FileNotFoundError:
        return 0


# ---------------------------------------------------------------------------
# worker liveness + summaries
# ---------------------------------------------------------------------------

def _worker_path(base_dir: Path) -> Path:
    return Path(base_dir) / "jobs" / WORKER_FILE


def write_worker_heartbeat(base_dir: Path, worker_id: str, **info: Any) -> None:
    p = _worker_path(base_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(f".tmp{os.getpid()}.{threading.get_ident()}")  # threads of one worker share the pid
    tmp.write_text(json.dumps({"worker_id": worker_id, "pid": os.getpid(), "at": _now(), "at_iso": _iso(_now()), **info}))
    os.replace(tmp, p)


def worker_alive(base_dir: Path, max_age_s: Optional[float] = None) -> Optional[dict[str, Any]]:
    """The worker's last heartbeat record if it is fresh, else None."""
    max_age_s = max_age_s if max_age_s is not None else float(os.environ.get("OUTER_LOOP_WORKER_MAX_AGE_S", "60") or 60)
    try:
        rec = json.loads(_worker_path(base_dir).read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    return rec if (_now() - float(rec.get("at", 0))) <= max_age_s else None


def summary(base_dir: Path) -> dict[str, Any]:
    """Read-only counts for ``rails.snapshot`` (never creates the database)."""
    out = {"worker_alive": bool(worker_alive(base_dir)), "queued": 0, "running": 0, "unexpired_leases": 0, "expired_leases": 0}
    try:
        with connect(base_dir, create=False) as con:
            now = _now()
            for st, n in con.execute("SELECT status, COUNT(*) FROM jobs WHERE status IN ('queued','running') GROUP BY status"):
                out[st] = n
            out["unexpired_leases"] = con.execute("SELECT COUNT(*) FROM jobs WHERE status='running' AND lease_expires_at >= ?", (now,)).fetchone()[0]
            out["expired_leases"] = con.execute("SELECT COUNT(*) FROM jobs WHERE status='running' AND lease_expires_at < ?", (now,)).fetchone()[0]
    except FileNotFoundError:
        pass
    return out
