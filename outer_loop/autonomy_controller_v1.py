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
CLAIM_LEASE_S = 3600  # must exceed worst-case gate time (checks + suite, 300s each)


def _db(base: Path) -> sqlite3.Connection:
    d = base / ".autonomy"
    d.mkdir(mode=0o700, exist_ok=True)
    conn = sqlite3.connect(d / "ledger.db", timeout=30, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=30000")
    # Setting journal_mode=WAL repeatedly during concurrent reservations may
    # itself require an exclusive lock. Only switch modes when needed; retry
    # initialization if a competing first-time connection is switching WAL.
    for turn in range(30):
        try:
            if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                conn.execute("PRAGMA journal_mode=WAL")
            break
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or turn == 29:
                conn.close()
                raise
            time.sleep(0.05)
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
         workflow_receipt: dict[str, Any] | None, handoff_fn=None,
         extra_event_logs: list[Path] | None = None) -> dict[str, Any]:
    """`handoff_fn` lets the caller route the actual run_resume through an AUTHENTICATED channel
    (e.g. the HTTP MCP tool, whose bearer token yields the factory-builder identity). The default
    in-process path trusts the caller-supplied `authenticated_builder` string."""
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
    roles = role_receipts_v1.summarize_many([events, *(extra_event_logs or [])])
    if roles["status"] != "VERIFIED":  # A04: unverified roles block
        return {"status": "BLOCKED", "code": "ROLES_UNVERIFIED", "roles": roles}
    key = (args["project_id"], args["run_id"], job_id, ready["commit_sha"].lower())
    with closing(_db(base)) as conn:
        if not _claim(conn, key, "handoff"):  # A06/A15: replay, restart, double event
            row = conn.execute("SELECT state FROM ledger WHERE project_id=? AND run_id=? AND job_id=? AND sha=? AND stage='handoff'", key).fetchone()
            return {"status": "DUPLICATE", "ledger_state": row[0] if row else None}
        try:
            result = (handoff_fn or lifecycle.handoff)(
                base, job_id, gate="passed", expected_commit_sha=ready["commit_sha"],
                gate_evidence_ref=gate_evidence_ref, approval_ref=approval_ref,
                evidence_manifest_sha256=evidence_manifest_sha256,
                authenticated_builder=authenticated_builder, workflow_receipt=workflow_receipt)
        except BaseException as exc:  # never leave a row CLAIMED after a caught failure
            if isinstance(exc, Exception) and _submitted(base, job_id, ready["commit_sha"]):
                # The request reached the factory and advanced the run; only the reply was lost/garbled.
                _finish(conn, key, "handoff", "SUBMITTED", {"reconciled": f"{type(exc).__name__}: {exc}"[:200]})
                return {"status": "SUBMITTED", "reconciled": True}
            if isinstance(exc, Exception) and _transient(exc):  # nothing advanced: free the claim and retry, but bounded
                conn.execute("DELETE FROM ledger WHERE project_id=? AND run_id=? AND job_id=? AND sha=? AND stage='handoff'", key)
                tries = conn.execute("SELECT COUNT(*) FROM ledger WHERE project_id=? AND run_id=? AND job_id=? AND sha=? AND stage LIKE 'handoff-retry-%'", key).fetchone()[0]
                if tries < MAX_TRANSPORT_RETRIES:
                    _claim(conn, key, f"handoff-retry-{tries + 1}")
                    return {"status": "RETRY", "attempt": tries + 1, "reason": type(exc).__name__}
                _claim(conn, key, "handoff"); _finish(conn, key, "handoff", "BLOCKED", {"reason": "transport retries exhausted"})
                return {"status": "BLOCKED", "code": "TRANSPORT_RETRIES_EXHAUSTED"}
            _finish(conn, key, "handoff", "BLOCKED", {"reason": f"{type(exc).__name__}: {exc}"})
            if not isinstance(exc, Exception):
                raise
            return {"status": "BLOCKED", "code": "HANDOFF_REJECTED", "reason": str(exc)}
        _finish(conn, key, "handoff", result["status"], {"roles_sha": roles["event_log_sha256"]})
        return {"status": result["status"], "handoff": result, "roles": roles}


def _leaves(exc: BaseException) -> list[BaseException]:
    subs = getattr(exc, "exceptions", None)
    return [x for e in subs for x in _leaves(e)] if subs else [exc]


def _transient(exc: BaseException) -> bool:
    """Transport-level failure (connection refused/reset, timeout): nothing reached the factory. Permission,
    disk-full and other OS errors are NOT transient."""
    import errno
    import httpx
    ok = (ConnectionError, TimeoutError, httpx.TransportError)
    return all(isinstance(x, ok) or (isinstance(x, OSError) and x.errno in (errno.ECONNREFUSED, errno.ECONNRESET, errno.EHOSTUNREACH, errno.ETIMEDOUT))
               for x in _leaves(exc))


MAX_TRANSPORT_RETRIES = 5


def _submitted(base: Path, job_id: str, sha: str) -> bool:
    """True when the factory checkpoint already holds this exact submission (run is past await_inner_loop)."""
    try:
        job = lifecycle.jobstore.get(base, job_id)
        graph, config, _ = lifecycle._factory_run(base, job["args"]["project_id"], job["args"]["target"])
        snap = graph.get_state(config)
        return snap.next != ("await_inner_loop",) and (snap.values.get("submission") or {}).get("commit_sha", "").lower() == sha.lower()
    except Exception:
        return False


MERGE_FLAG = "OUTER_LOOP_AUTONOMY_MERGE_POLICY_REQUIRED"


def manifest_sha256(task_spec: dict[str, Any]) -> str:
    from . import autonomy_policy_v1 as pol
    return pol.manifest_sha256(task_spec["acceptance_criteria"])


def _git(cwd: str, *args: str) -> str:
    import subprocess
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        from . import autonomy_policy_v1 as pol
        raise pol.PolicyDenied("GIT_UNAVAILABLE", f"git {args[0]} failed")
    return out.stdout


FACTORY_RECORDS = frozenset({".outer_loop/" + n for n in (
    "submission.json", "EVAL_CONTEXT.md", "external_review_receipt.json", "evaluation_plan.json", "outcome.json",
    "evaluation_findings.json", "escalation.json", "LIVE_ARTIFACT.md")})


def changed_paths(wt: str, run_branch: str, verified_sha: str | None, base_sha: str) -> tuple[str, str, list[str]]:
    """(tip, verified, paths). `base_sha` is the commit recorded in graph state when the run started
    (never the mutable `master` ref). `paths` = everything the builder changed in base..verified,
    INCLUDING `.outer_loop/` (denied by policy). After `verified_sha` only the named factory record
    files, as regular files, may appear."""
    from . import autonomy_policy_v1 as pol
    import subprocess
    if not base_sha:
        raise pol.PolicyDenied("NO_RUN_BASE", "run start commit not recorded")
    tip = _git(wt, "rev-parse", "HEAD").strip()
    if _git(wt, "rev-parse", run_branch).strip() != tip:
        raise pol.PolicyDenied("BRANCH_HEAD_MISMATCH", "worktree HEAD is not the run branch tip")
    verified = verified_sha or tip
    for anc, desc in ((base_sha, verified), (verified, tip)):
        if subprocess.run(["git", "merge-base", "--is-ancestor", anc, desc], cwd=wt).returncode != 0:
            raise pol.PolicyDenied("HISTORY_REWRITTEN", "run base/verified commit is not an ancestor of the tip")

    def raw(a: str, b: str) -> list[tuple[list[str], str]]:
        out = _git(wt, "diff", "--raw", "--no-renames", "-z", a, b).split("\0")
        return [(m.lstrip(":").split(), n) for m, n in zip(out[0::2], out[1::2])]

    for modes, name in raw(verified, tip):
        if name not in FACTORY_RECORDS or modes[1] != "100644":
            raise pol.PolicyDenied("POST_VERIFICATION_CHANGE", name)
    paths: list[str] = []
    for modes, name in raw(base_sha, verified):
        if "120000" in modes[:2] or "160000" in modes[:2]:
            raise pol.PolicyDenied("SYMLINK_OR_SUBMODULE", name)
        paths.append(name)
    return tip, verified, paths


def gate_row(base: Path, project: str, run_id: str, sha: str) -> str | None:
    return (gate_detail(base, project, run_id, sha) or (None, {}))[0]


def gate_detail(base: Path, project: str, run_id: str, sha: str) -> tuple[str, dict] | None:
    with closing(_db(Path(base))) as conn:
        row = conn.execute("SELECT state, detail FROM ledger WHERE project_id=? AND run_id=? AND job_id='-' AND sha=? AND stage='gate'",
                           (project, run_id, sha)).fetchone()
    return (row[0], json.loads(row[1] or "{}")) if row else None


def require_merge_policy(state: dict[str, Any], base_dir: str | Path) -> dict[str, Any] | None:
    """Called by the graph promote node. Flag OFF => legacy behaviour unchanged.
    Flag ON => raises PolicyDenied (graph stays at promote, retryable) unless:
      1. an owner-signed policy authorizes this project, frozen criteria, every changed path and budget; and
      2. the exact tip SHA was verified AFTER the work finished (low-risk: ledger gate PASS + gate receipt;
         protected: an authenticated independent reviewer that is NOT the deterministic gate).
    Returns the SHA the caller MUST merge (never the mutable branch name)."""
    if os.environ.get(MERGE_FLAG) != "1":
        return None
    from . import autonomy_policy_v1 as pol, autonomy_policy_store_v1 as store
    signed, _ = store.for_project(state["project_id"])
    head = (state.get("submission") or {}).get("commit_sha", "")  # the SHA that was reviewed/gated
    tip, _, paths = changed_paths(state["worktree_path"], state["run_branch"], head, state.get("run_base_sha", ""))
    auth = pol.authorize_merge(signed, project_id=state["project_id"],
                               manifest_sha256=manifest_sha256(state["task_spec"]), changed_paths=paths)
    policy, run_id, project = auth["policy"], f"run-{state['run_number']}", state["project_id"]
    receipt = state.get("external_review_receipt") or {}
    client = receipt.get("_authenticated_reviewer_client_id")
    if receipt.get("artifact_commit_sha") != head:
        raise pol.PolicyDenied("REVIEW_SHA_MISMATCH", "review does not cover the exact tip SHA")
    if policy["tier"] == "autonomous_low_risk":
        row = gate_detail(Path(base_dir), project, run_id, head)
        if client != pol.GATE_ID or not row or row[0] != "PASS":
            raise pol.PolicyDenied("GATE_NOT_VERIFIED", "no deterministic gate PASS recorded for this exact SHA")
        if row[1].get("policy_sha256") != auth["policy_sha256"]:  # a re-signed/weaker policy cannot reuse an old PASS
            raise pol.PolicyDenied("POLICY_CHANGED_SINCE_GATE", "gate PASS was produced under a different policy")
    elif not client or client == pol.GATE_ID:
        raise pol.PolicyDenied("INDEPENDENT_REVIEW_REQUIRED", "protected tier needs an authenticated independent reviewer")
    with closing(_db(Path(base_dir))) as conn:
        conn.execute("BEGIN IMMEDIATE")  # count+claim atomically: concurrent promotes cannot both slip under max_runs
        try:
            runs = {r[0] for r in conn.execute("SELECT run_id FROM ledger WHERE project_id=? AND stage='merge-auth'", (project,))}
            if run_id not in runs and len(runs) >= policy["budget"]["max_runs"]:
                raise pol.PolicyDenied("BUDGET_EXHAUSTED", "policy max_runs reached")
            _claim(conn, (project, run_id, "-", head), "merge-auth")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    auth["head_sha"] = tip  # merge exactly the branch tip; it differs from `head` only by factory records
    return auth
