"""Canonical, Owner-gated Principal shell dispatch for an existing factory run.

This is an explicitly privileged local aipc operation, NOT an MCP authentication
substitute. Never set feature flags or skip a gate in-process. The factory
worker and autonomy daemon remain responsible for execution and promotion.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any

from . import (autonomy_policy_store_v1 as store, autonomy_policy_v1 as policy,
               autonomous_preflight_v1 as infra, executor_vnext as executor,
               executor_lifecycle_vnext as lifecycle, goal_delegation_v1 as goal,
               rails, jobstore, role_receipts_v1 as receipts, attempt_ledger_v1 as attempts)

SCHEMA = "principal-approved-dispatch.v1"
RUN = re.compile(r"run-[1-9][0-9]{0,7}\Z")
RUN_JOB = re.compile(r"run-[1-9][0-9]{0,7}(?:-a[1-9][0-9]{0,7})?\Z")
GIT_TIMEOUT = 12
GENERATED = (".pyc", ".pyo")
GENERATED_DIRS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache")


class DispatchDenied(ValueError):
    """A non-retryable pre-dispatch failure. Does not consume a run or job."""


def _git(worktree: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(worktree), *args],
                          capture_output=True, text=True, timeout=GIT_TIMEOUT,
                          check=False)
    if proc.returncode:
        raise DispatchDenied("GIT_PRECHECK_FAILED: " + " ".join(args))
    return proc.stdout.strip()


def _bounded_request(raw: Any) -> dict[str, Any]:
    required = {"schema_version", "project_id", "run_id", "thread_id",
                "task", "goal_contract", "timeout_s", "max_turns", "playbooks"}
    if not isinstance(raw, dict) or not required.issubset(raw) or set(raw) - required - {"target_run_id"}:
        raise DispatchDenied("INVALID_REQUEST_SCHEMA")
    if raw["schema_version"] != SCHEMA:
        raise DispatchDenied("INVALID_REQUEST_VERSION")
    if not isinstance(raw["project_id"], str) or not store.PROJECT.fullmatch(raw["project_id"]):
        raise DispatchDenied("INVALID_PROJECT")
    if not isinstance(raw["run_id"], str) or not RUN_JOB.fullmatch(raw["run_id"]):
        raise DispatchDenied("INVALID_RUN")
    target = raw.get("target_run_id", raw["run_id"])
    if not isinstance(target, str) or not RUN.fullmatch(target):
        raise DispatchDenied("INVALID_TARGET_RUN")
    if target != raw["run_id"] and not re.fullmatch(re.escape(target) + r"-a[1-9][0-9]{0,7}", raw["run_id"]):
        raise DispatchDenied("RUN_TARGET_MISMATCH")
    if not isinstance(raw["thread_id"], str) or not executor.THREAD.fullmatch(raw["thread_id"]):
        raise DispatchDenied("INVALID_THREAD")
    if not isinstance(raw["task"], str) or not 1 <= len(raw["task"].strip()) <= 24000:
        raise DispatchDenied("INVALID_TASK")
    if not isinstance(raw["timeout_s"], int) or isinstance(raw["timeout_s"], bool) or not 60 <= raw["timeout_s"] <= 21600:
        raise DispatchDenied("INVALID_TIMEOUT")
    if not isinstance(raw["max_turns"], int) or isinstance(raw["max_turns"], bool) or not 1 <= raw["max_turns"] <= 100:
        raise DispatchDenied("INVALID_TURNS")
    if not isinstance(raw["playbooks"], list) or len(raw["playbooks"]) > 12 or any(
            not isinstance(x, str) or not executor.ID.fullmatch(x) for x in raw["playbooks"]):
        raise DispatchDenied("INVALID_PLAYBOOKS")
    goal.validate_goal_contract(raw["goal_contract"], thread_id=raw["thread_id"],
                                run_id=raw["run_id"], max_turns=raw["max_turns"],
                                timeout_s=raw["timeout_s"])
    return raw


def _frozen_ok(worktree: Path, frozen: dict[str, str]) -> None:
    for name, expected in frozen.items():
        if not isinstance(name, str) or not name or "\\" in name:
            raise DispatchDenied("UNSAFE_FROZEN_PATH")
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise DispatchDenied("UNSAFE_FROZEN_PATH")
        candidate = worktree
        for part in relative.parts:
            candidate = candidate / part
            if candidate.is_symlink():
                raise DispatchDenied("SYMLINK_FROZEN_PATH")
        if not candidate.is_file() or not candidate.resolve().is_relative_to(worktree.resolve()):
            raise DispatchDenied("MISSING_FROZEN_FILE: " + name)
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != expected:
            raise DispatchDenied("FROZEN_FILE_MISMATCH: " + name)


def _target(request: dict[str, Any]) -> str:
    return request.get("target_run_id", request["run_id"])


def _executor_args(request: dict[str, Any]) -> dict[str, Any]:
    return {"project_id": request["project_id"], "run_id": request["run_id"],
            "target": _target(request), "task": request["task"],
            "thread_id": request["thread_id"], "playbooks": request["playbooks"],
            "timeout_s": request["timeout_s"], "max_turns": request["max_turns"],
            "goal_contract": request["goal_contract"]}


def _correction_detail(request: dict[str, Any], policy_hash: str) -> dict[str, Any]:
    return {"schema_version": "canonical-corrective-attempt.v1",
            "policy_sha256": policy_hash, "canonical_args": _executor_args(request)}


def _verify_correction(base: Path, request: dict[str, Any], pol: dict[str, Any],
                       policy_hash: str, worktree: Path, preflight_report: dict[str, Any]) -> None:
    project, run_id, target = request["project_id"], request["run_id"], _target(request)
    if len([b for b in request["playbooks"] if b.startswith("bmad-")]) != 1:
        raise DispatchDenied("CORRECTION_REQUIRES_ONE_BMAD_PLAYBOOK")
    chain = sorted((j for j in jobstore.list_jobs(base, 10000)
                    if j["tool"] == "executor_vnext_run"
                    and j["args"].get("project_id") == project
                    and j["args"].get("target") == target
                    and j["args"].get("run_id") != run_id),
                   key=lambda j: j["created_at"])
    if not chain or any(j["status"] in ("queued", "running") for j in chain):
        raise DispatchDenied("NO_QUIESCENT_PRIOR_JOB")
    previous = chain[-1]
    result = previous.get("result") or {}
    if previous["status"] != "done" or result.get("status") != "SELF_EVALUATED_PASS":
        raise DispatchDenied("PRIOR_JOB_NOT_SELF_PASS")
    root = base / "executor-evidence" / project / previous["args"]["run_id"]
    try:
        report = json.loads((root / "report.json").read_text())
        head = (report.get("report") or {}).get("head_sha")
    except (OSError, ValueError, TypeError):
        raise DispatchDenied("PRIOR_EXECUTOR_REPORT_MISSING")
    if head != _git(worktree, "rev-parse", "HEAD"):
        raise DispatchDenied("PRIOR_EXECUTOR_HEAD_CHANGED")
    from .executor_evidence import EvidenceRun
    verified = EvidenceRun(base, project, previous["args"]["run_id"]).verify()
    if result.get("evidence_manifest_sha256") != verified["manifest_sha256"]:
        raise DispatchDenied("PRIOR_EXECUTOR_EVIDENCE_CHANGED")
    old_receipt = receipts.workflow_receipt_from_report(
        root, root / "raw" / "claude-events.jsonl", preflight_report)
    if (old_receipt is not None and previous["args"].get("goal_contract", {}).get("approval_ref")
            == "policy:" + str(pol["policy_id"])):
        raise DispatchDenied("NO_CORRECTIVE_BLOCKER")
    detail = _correction_detail(request, policy_hash)
    recorded = attempts.existing(base, project, run_id)
    if recorded is not None:
        if recorded != detail:
            raise DispatchDenied("CORRECTIVE_ATTEMPT_REPLAY_MISMATCH")
    else:
        number = int(run_id.rsplit("-a", 1)[1])
        if (number != attempts.used(base, project) + 1
                or number > pol["budget"]["max_repair_attempts"]):
            raise DispatchDenied("SIGNED_CORRECTIVE_BUDGET_EXCEEDED")


def check(base_dir: str | Path, request: dict[str, Any]) -> dict[str, Any]:
    """Read-only project, runtime, Git, signature and run admission checks.

    Does NOT authenticate the Principal's shell identity. The shell must already
    be a trusted, explicitly authorized aipc control-plane session.
    """
    request = _bounded_request(request)
    executor.ensure_account()
    base = Path(base_dir).resolve(strict=True)
    if rails.is_paused(base):
        raise DispatchDenied("FACTORY_PAUSED")
    if os.environ.get("OUTER_LOOP_RUNTIME_GUARDS") != "strict":
        raise DispatchDenied("STRICT_RUNTIME_REQUIRED")
    if os.environ.get("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT") != "1" or os.environ.get("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1") != "1":
        raise DispatchDenied("EXECUTOR_AND_GOAL_FLAGS_REQUIRED_IN_CALLER")
    report = infra.inspect(require_goal=True)
    if report["status"] != "PASS":
        raise DispatchDenied("RUNTIME_PREFLIGHT: " + ",".join(report["errors"]))
    if not executor.isolation_enabled():
        raise DispatchDenied("EXECUTOR_SANDBOX_REQUIRED")
    if not executor.structured_enabled():
        raise DispatchDenied("STRUCTURED_EXECUTOR_REPORT_REQUIRED_IN_CALLER")
    project, run_id = request["project_id"], request["run_id"]
    signed, pol = store.for_project(project)
    policy.validate_shape(pol)
    if pol["tier"] == "experimental":
        raise DispatchDenied("EXPERIMENTAL_POLICY_CANNOT_AUTO_DISPATCH")
    target = _target(request)
    number = int(target.split("-")[1])
    if number > pol["budget"]["max_runs"]:
        raise DispatchDenied("SIGNED_RUN_BUDGET_EXCEEDED")
    contract = request["goal_contract"]
    if contract["approval_ref"] != "policy:" + str(pol["policy_id"]):
        raise DispatchDenied("GOAL_APPROVAL_REF_MISMATCH")
    if contract["manifest_sha256"] != pol["manifest_sha256"]:
        raise DispatchDenied("GOAL_MANIFEST_MISMATCH")
    if contract["thread_id"] != request["thread_id"] or contract["run_id"] != run_id:
        raise DispatchDenied("GOAL_RUN_THREAD_MISMATCH")
    graph, config, n = lifecycle._factory_run(base, project, target)
    snapshot = graph.get_state(config)
    if snapshot.next != ("await_inner_loop",):
        raise DispatchDenied("RUN_NOT_WAITING_FOR_EXECUTOR")
    state = snapshot.values
    if state.get("project_id") != project or state.get("run_number") != n:
        raise DispatchDenied("RUN_STATE_MISMATCH")
    from .autonomy_controller_v1 import manifest_sha256
    if manifest_sha256(state["task_spec"]) != pol["manifest_sha256"]:
        raise DispatchDenied("LIVE_CRITERIA_MANIFEST_MISMATCH")
    wt = executor.resolve_worktree(base, project, target)
    if Path(state["worktree_path"]).resolve(strict=True) != wt:
        raise DispatchDenied("RUN_WORKTREE_MISMATCH")
    if _git(wt, "branch", "--show-current") != state["run_branch"]:
        raise DispatchDenied("RUN_BRANCH_MISMATCH")
    _frozen_ok(wt, pol["frozen_files"])
    tracked = _git(wt, "ls-files", "-z").split("\x00")
    generated = [x for x in tracked if x and (x.endswith(GENERATED) or
                 any(part in GENERATED_DIRS for part in PurePosixPath(x).parts))]
    if generated:
        raise DispatchDenied("TRACKED_GENERATED_FILES: " + ",".join(generated[:5]))
    if _git(wt, "status", "--porcelain", "--untracked-files=no"):
        raise DispatchDenied("TRACKED_WORKTREE_DIRTY")
    bmad = [name for name in request["playbooks"] if name.startswith("bmad-")]
    if len(bmad) > 1:
        raise DispatchDenied("MULTIPLE_PRIMARY_BMAD_PLAYBOOKS")
    catalog = (Path(__file__).resolve().parent / "playbooks").resolve(strict=True)
    for name in request["playbooks"]:
        book = catalog / (name + ".md")
        if book.is_symlink() or not book.is_file() or not book.resolve().is_relative_to(catalog):
            raise DispatchDenied("PLAYBOOK_NOT_INSTALLED: " + name)
    policy_hash = hashlib.sha256(policy.canonical(pol)).hexdigest()
    if run_id != target:
        _verify_correction(base, request, pol, policy_hash, wt, report)
    return {"status": "PASS", "project_id": project, "run_id": run_id,
            "target_run_id": target,
            "primary_method": "bmad" if bmad else "claude-native",
            "policy_id": pol["policy_id"], "tier": pol["tier"],
            "policy_sha256": policy_hash,
            "goal_contract_sha256": goal.contract_sha256(contract),
            "run_branch": state["run_branch"], "worktree": str(wt),
            "read_only_preflight": True, "shell_actor_authenticated": False,
            "independent_review_proven": False}


def dispatch(base_dir: str | Path, request: dict[str, Any], *, dry_run: bool = True) -> dict[str, Any]:
    readiness = check(base_dir, request)
    if dry_run:
        return readiness
    if _target(request) != request["run_id"]:
        attempts.reserve(base_dir, request["project_id"], request["run_id"],
                         store.for_project(request["project_id"])[1]["budget"]["max_repair_attempts"],
                         _correction_detail(request, readiness["policy_sha256"]))
    result = executor.enqueue(base_dir, **_executor_args(request))
    return {**readiness, "status": "ENQUEUED", "job_id": result["job_id"],
            "queue_state": result["status"], "deduplicated": result.get("deduplicated", False)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-dir", type=Path, required=True)
    parser.add_argument("--request", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--enqueue", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.request.is_symlink() or args.request.stat().st_size > 128 * 1024:
            raise DispatchDenied("UNSAFE_OR_OVERSIZED_REQUEST")
        raw = json.loads(args.request.read_text())
        answer = dispatch(args.base_dir, raw, dry_run=not args.enqueue)
    except (DispatchDenied, policy.PolicyDenied, ValueError, OSError, RuntimeError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}))
        return 2
    print(json.dumps(answer, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
