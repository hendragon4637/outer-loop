"""Idempotent post-job continuation for the autonomous lifecycle (flag OFF by default).

step() advances ONE executor job through guarded stages, each recorded exactly
once in a sqlite ledger keyed by (project, run, job, SHA, stage). It composes
existing guarded primitives (executor_lifecycle_vnext.handoff, strict review,
promoter). It never synthesizes a builder identity, workflow receipt, approval
or review, and it never reads SELF_EVALUATED_PASS as acceptance.
Missing/unauthenticated gate => durable BLOCKED, never a soft pass.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from . import executor_lifecycle_vnext as lifecycle, role_receipts_v1, runtime_guardrails

FLAG = "OUTER_LOOP_AUTONOMY_CONTROLLER_V1"
CLAIM_LEASE_S = 900


def _db(base: Path) -> sqlite3.Connection:
    d = base / ".autonomy"
    d.mkdir(mode=0o700, exist_ok=True)
    conn = sqlite3.connect(d / "ledger.db", timeout=30, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS ledger(
        project_id TEXT, run_id TEXT, job_id TEXT, sha TEXT, stage TEXT,
        state TEXT NOT NULL, detail TEXT, at REAL,
        PRIMARY KEY(project_id, run_id, job_id, sha, stage))""")
    return conn


def _claim(conn, key: tuple, stage: str) -> bool:
    """Atomic: exactly one caller wins a (key, stage). Losers are duplicates."""
    try:
        conn.execute("INSERT INTO ledger VALUES(?,?,?,?,?,?,?,?)", (*key, stage, "CLAIMED", "", time.time()))
        return True
    except sqlite3.IntegrityError:
        # Crash window: reclaim a CLAIMED row only after the lease lapsed; CAS on the old timestamp.
        cur = conn.execute("UPDATE ledger SET at=? WHERE project_id=? AND run_id=? AND job_id=? AND sha=? AND stage=? "
                           "AND state='CLAIMED' AND at<?", (time.time(), *key, stage, time.time() - CLAIM_LEASE_S))
        return cur.rowcount == 1


def _finish(conn, key: tuple, stage: str, state: str, detail: Any) -> None:
    conn.execute("UPDATE ledger SET state=?, detail=?, at=? WHERE project_id=? AND run_id=? AND job_id=? AND sha=? AND stage=? AND state='CLAIMED'",
                 (state, json.dumps(detail, default=str)[:4000], time.time(), *key, stage))


def ledger_rows(base: Path) -> list[dict[str, Any]]:
    with closing(_db(Path(base))) as conn:
        cur = conn.execute("SELECT project_id,run_id,job_id,sha,stage,state,detail FROM ledger ORDER BY at")
        return [dict(zip(("project_id", "run_id", "job_id", "sha", "stage", "state", "detail"), r)) for r in cur]


def step(base_dir: str | Path, job_id: str, *, gate_evidence_ref: str, approval_ref: str,
         evidence_manifest_sha256: str, authenticated_builder: str | None,
         workflow_receipt: dict[str, Any] | None) -> dict[str, Any]:
    if os.environ.get(FLAG) != "1":
        return {"status": "DISABLED"}
    if runtime_guardrails.mode() != "strict":
        return {"status": "BLOCKED", "code": "STRICT_REQUIRED"}
    base = Path(base_dir).resolve(strict=True)
    try:
        ready = lifecycle.inspect_handoff(base, job_id)
    except ValueError as exc:
        return {"status": "BLOCKED", "code": "NOT_INSPECTABLE", "reason": str(exc)}
    if not ready["can_handoff"]:
        return {"status": "NOT_READY", "blockers": ready["blockers"]}
    if not ready["executor_self_evaluated"]:
        return {"status": "BLOCKED", "code": "EXECUTOR_NOT_PASSING"}  # A03: INCOMPLETE/FAILED never advances
    job = lifecycle.jobstore.get(base, job_id)
    args = job["args"]
    events = base / "executor-evidence" / args["project_id"] / args["run_id"] / "raw" / "claude-events.jsonl"
    roles = role_receipts_v1.summarize(events)
    if roles["status"] != "VERIFIED":  # A04: unverified roles block
        return {"status": "BLOCKED", "code": "ROLES_UNVERIFIED", "roles": roles}
    key = (args["project_id"], args["run_id"], job_id, ready["commit_sha"].lower())
    with closing(_db(base)) as conn:
        if not _claim(conn, key, "handoff"):  # A06/A15: replay, restart, double event
            row = conn.execute("SELECT state FROM ledger WHERE project_id=? AND run_id=? AND job_id=? AND sha=? AND stage='handoff'", key).fetchone()
            return {"status": "DUPLICATE", "ledger_state": row[0] if row else None}
        try:
            result = lifecycle.handoff(
                base, job_id, gate="passed", expected_commit_sha=ready["commit_sha"],
                gate_evidence_ref=gate_evidence_ref, approval_ref=approval_ref,
                evidence_manifest_sha256=evidence_manifest_sha256,
                authenticated_builder=authenticated_builder, workflow_receipt=workflow_receipt)
        except BaseException as exc:  # never leave a row CLAIMED after a caught failure
            _finish(conn, key, "handoff", "BLOCKED", {"reason": f"{type(exc).__name__}: {exc}"})
            if not isinstance(exc, Exception):
                raise
            return {"status": "BLOCKED", "code": "HANDOFF_REJECTED", "reason": str(exc)}
        _finish(conn, key, "handoff", result["status"], {"roles_sha": roles["event_log_sha256"]})
        return {"status": result["status"], "handoff": result, "roles": roles}


MERGE_FLAG = "OUTER_LOOP_AUTONOMY_MERGE_POLICY_REQUIRED"


def manifest_sha256(task_spec: dict[str, Any]) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(task_spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _git(cwd: str, *args: str) -> str:
    import subprocess
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        from . import autonomy_policy_v1 as pol
        raise pol.PolicyDenied("GIT_UNAVAILABLE", f"git {args[0]} failed")
    return out.stdout


def require_merge_policy(state: dict[str, Any], base_dir: str | Path) -> dict[str, Any] | None:
    """Called by the graph promote node. Flag OFF => legacy behaviour unchanged.
    Flag ON => raises PolicyDenied (graph stays at promote, retryable) unless an owner-signed
    autonomous_low_risk policy bound to this run and exact head SHA covers every changed path.
    Returns the authorization incl. the SHA the caller MUST merge (not the mutable branch)."""
    if os.environ.get(MERGE_FLAG) != "1":
        return None
    from . import autonomy_policy_v1 as pol
    wt = state["worktree_path"]
    path = os.environ.get("OUTER_LOOP_AUTONOMY_POLICY_FILE", "")
    try:
        signed = json.loads(Path(path).read_text()) if path else None
    except (OSError, ValueError):
        signed = None
    head = _git(wt, "rev-parse", "HEAD").strip()
    if _git(wt, "rev-parse", state["run_branch"]).strip() != head:
        raise pol.PolicyDenied("BRANCH_HEAD_MISMATCH", "worktree HEAD is not the run branch tip")
    base = _git(wt, "merge-base", "master", head).strip()
    raw = _git(wt, "diff", "--raw", "--no-renames", "-z", base, head).split("\0")
    paths: list[str] = []
    for meta, name in zip(raw[0::2], raw[1::2]):  # ":old new oldsha newsha status"
        if meta.split()[1] in ("120000", "160000") or meta.split()[0].lstrip(":") in ("120000", "160000"):
            raise pol.PolicyDenied("SYMLINK_OR_SUBMODULE", name)
        if name != ".outer_loop/outcome.json":  # only the exact factory-written outcome record is exempt
            paths.append(name)
    auth = pol.authorize_merge(signed, project_id=state["project_id"],
                               manifest_sha256=manifest_sha256(state["task_spec"]),
                               run_id=f"run-{state['run_number']}", head_sha=head, changed_paths=paths)
    with closing(_db(Path(base_dir))) as conn:  # single-use record; same run+SHA re-authorization is idempotent
        _claim(conn, (state["project_id"], f"run-{state['run_number']}", "-", head), "merge-auth")
    return auth
