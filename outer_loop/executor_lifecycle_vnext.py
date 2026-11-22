"""Gated, idempotent Executor vNext -> factory run_resume integration.

This is an explicit transition connector, NOT self-PASS auto-acceptance.
It refuses standalone workspace jobs and never merges, deploys, grades,
promotes references, approves a review, or silently skips factory pauses.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import os
import re
import fcntl

from . import graph as graph_mod
from . import git_ops, jobstore, status as status_mod
from .executor_evidence import EvidenceRun

PROJECT_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}$")
RUN_TARGET = re.compile(r"^run-([1-9][0-9]{0,7})$")
SHA = re.compile(r"^[a-fA-F0-9]{40}$")


def _factory_run(base: Path, project_id: str, target: str):
    if not PROJECT_ID.fullmatch(project_id):
        raise ValueError("invalid project identity")
    match = RUN_TARGET.fullmatch(target)
    if not match:
        raise ValueError("only factory-managed run-N worktrees can be resumed")
    number = int(match.group(1))
    graph = graph_mod.build_graph(
        graph_mod.build_checkpointer(str(base / "checkpoints.db")))
    config = {"configurable": {
        "thread_id": f"{project_id}/run-{number}",
        "base_dir": str(base)}}
    return graph, config, number


def inspect_handoff(base_dir: str | Path, job_id: str) -> dict[str, Any]:
    """Read job and factory state; return a proposed next step, never mutate run."""
    base = Path(base_dir).resolve(strict=True)
    job = jobstore.get(base, job_id)
    if not job or job["tool"] != "executor_vnext_run":
        raise ValueError("not an Executor vNext job")
    args = job["args"]
    graph, config, number = _factory_run(base, args["project_id"], args["target"])
    status = status_mod.get_status(graph, config)
    snapshot = graph.get_state(config).values
    worktree = Path(snapshot.get("worktree_path") or "")
    expected = (base / "worktrees" / args["project_id"] / args["target"]).resolve()
    if not worktree.is_dir() or worktree.resolve() != expected:
        raise ValueError("run worktree does not match queued executor target")
    outcome = job.get("result") if isinstance(job.get("result"), dict) else {}
    result: dict[str, Any] = {
        "job_id": job_id, "project_id": args["project_id"], "run_number": number,
        "queue_state": job["status"], "executor_status": outcome.get("status"),
        "factory_phase": status.get("phase"),
        "executor_self_evaluated": outcome.get("status") == "SELF_EVALUATED_PASS",
        "factory_accepted": status.get("phase") == "finished"
                            and status.get("outcome") not in (None, "escalated"),
        "next_action": status.get("next_action"),
        "can_handoff": False,
        "blockers": [],
    }
    if job["status"] != "done":
        result["blockers"].append("executor job is not done")
    if status.get("phase") != "awaiting_harness":
        result["blockers"].append("run is not paused at await_inner_loop")
    if job["status"] == "done" and outcome.get("status") not in (
            "SELF_EVALUATED_PASS", "INCOMPLETE", "FAILED"):
        result["blockers"].append("unknown executor result status")
    result["can_handoff"] = not result["blockers"]
    if result["can_handoff"]:
        result["commit_sha"] = git_ops.get_commit_sha(worktree)
        result["required_evidence"] = (
            "Explicit owner-approved manifest; real tested gate receipt; "
            "verified executor evidence manifest; pinned worktree HEAD."
        )
    return result


def handoff(base_dir: str | Path, job_id: str, *,
            gate: str, expected_commit_sha: str, gate_evidence_ref: str,
            approval_ref: str, evidence_manifest_sha256: str,
            authenticated_builder: str | None = None,
            workflow_receipt: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute exactly one guarded run_resume submission; all other pauses stay.

    gate_evidence_ref and approval_ref are caller claims, not independent
    cryptographic review proofs. The actual factory graph and its mode checks
    decide whether the transition is permitted. No self-approval occurs here.
    """
    if os.environ.get("OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT") != "1":
        raise RuntimeError("Executor lifecycle handoff feature is disabled")
    if gate not in ("passed", "failed"):
        raise ValueError("gate must be passed or failed")
    if not SHA.fullmatch(expected_commit_sha):
        raise ValueError("expected_commit_sha must be a full commit SHA")
    if not re.fullmatch(r"[a-f0-9]{64}", evidence_manifest_sha256):
        raise ValueError("invalid evidence manifest SHA-256")
    if not gate_evidence_ref.strip() or not approval_ref.strip():
        raise ValueError("real gate evidence and owner approval references required")
    # The old convenience fallback produced a synthetic workflow receipt. It
    # was never sufficient for strict-mode validation and could mislead callers
    # into thinking an Executor self-PASS had established a real test gate.
    # Protected continuation requires a caller-supplied, evidence-backed
    # receipt that the existing runtime guardrails validate against the run.
    if not isinstance(workflow_receipt, dict) or not workflow_receipt:
        raise ValueError("an explicit evidence-backed workflow_receipt is required")
    from .runtime_guardrails import mode, validate_builder_submission
    if mode() == "strict" and not authenticated_builder:
        raise ValueError("strict handoff requires an authenticated factory-builder actor")
    readiness = inspect_handoff(base_dir, job_id)
    if not readiness["can_handoff"]:
        return {"status": "NOT_READY", "readiness": readiness}
    base = Path(base_dir).resolve(strict=True)
    job = jobstore.get(base, job_id)
    args = job["args"]
    outcome = job.get("result") or {}
    if gate == "passed" and outcome.get("status") != "SELF_EVALUATED_PASS":
        raise ValueError("cannot record a passed gate for incomplete executor")
    if expected_commit_sha.lower() != readiness["commit_sha"].lower():
        raise ValueError("worktree HEAD differs from expected review commit")
    evidence_file = base / "executor-evidence" / args["project_id"] / args["run_id"] / "manifest.json"
    if evidence_file.is_symlink() or not evidence_file.is_file():
        raise ValueError("executor evidence manifest is missing")
    verified = EvidenceRun(base, args["project_id"], args["run_id"]).verify()
    if verified["manifest_sha256"] != evidence_manifest_sha256:
        raise ValueError("executor evidence manifest hash mismatch")
    graph, config, number = _factory_run(base, args["project_id"], args["target"])
    submission = {
        # validate_builder_submission accepts the supported cloud-client
        # value "claude-code"; "claude-code-vnext" is not an allowed value.
        "harness_used": "claude-code",
        "commit_sha": expected_commit_sha.lower(),
        "inner_loop_gate_status": gate,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "workflow_receipt": workflow_receipt,
    }
    if authenticated_builder:
        submission["builder_session_id"] = authenticated_builder
    # Check the full server-side strict submission contract BEFORE claiming the
    # lock: unsupported method, missing invocations or unsupported client must
    # all fail closed. Graph.resume_run validates again at the checkpoint.
    if mode() == "strict":
        errors = validate_builder_submission(submission, expected_commit=readiness["commit_sha"])
        if errors:
            raise ValueError("strict builder submission rejected: " + "; ".join(errors))
    # Serialize concurrent handoff requests. Without this process-spanning
    # lock two callers can both observe await_inner_loop and double-resume.
    locks = base / ".rails" / "lifecycle-vnext-locks"
    locks.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = locks / (args["project_id"] + "-" + args["target"] + ".lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Re-read graph state under the lock; mode/pinned guards remain in
        # graph.resume_run and cannot be bypassed by this bridge.
        current = status_mod.get_status(graph, config)
        if current.get("phase") != "awaiting_harness":
            return {"status": "ALREADY_TRANSITIONED", "factory": current}
        result = graph_mod.resume_run(graph, config, submission)
        next_status = status_mod.get_status(graph, config)
    return {"status": "SUBMITTED", "project_id": args["project_id"],
            "run_number": number, "executor_job_id": job_id,
            "gate_evidence_ref": gate_evidence_ref,
            "approval_ref": approval_ref, "factory": next_status,
            "paused": graph_mod.is_paused(result),
            "independent_review_proven": False,
            "next_action": next_status.get("next_action")}
