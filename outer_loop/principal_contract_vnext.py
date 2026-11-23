"""Outer Loop Principal tool-routing contract (advisory, never an authorization).

This makes the preferred MCP-first workflow discoverable to Claude Desktop.
It does not claim to constrain the model, grant permissions or start jobs.
"""
from __future__ import annotations

from typing import Any

STAGES = (
    {"stage": "orient", "tools": ["run_status", "job_list", "backlog_list"],
     "rule": "Read existing factory state before planning. Never infer missing records."},
    {"stage": "register", "tools": ["init_project", "northstar_edit", "draft_start", "backlog_list"],
     "rule": "Use factory project, North Star and task-spec records. Reuse existing IDs."},
    {"stage": "references", "tools": [
        "reference_search_vnext_multi", "reference_get", "reference_preview",
        "reference_package_vnext_get", "reference_evidence_vnext_publish"],
     "rule": "Search EACH owner-requested domain; distinguish pending from approved. Publish verifiable previews, not only IDs."},
    {"stage": "run_prepare", "tools": [
        "playbook_activation_propose", "run_start", "run_status", "run_submit_evaluation_plan"],
     "rule": "Bind a real task spec and factory worktree; preserve manifest version and approval."},
    {"stage": "delegate", "tools": ["executor_vnext_enqueue", "executor_vnext_status"],
     "rule": "Requires explicit owner approval. When goal-v1 is enabled, bind a versioned Principal North Star/task spec/manifest/approval/Plannotator contract with measurable acceptance criteria; every task uses native Claude Code /goal. A planning message is never an executable dispatcher."},
    {"stage": "resume", "tools": ["executor_vnext_lifecycle_handoff", "run_resume", "run_status"],
     "rule": "Do not translate a Claude self-PASS into a verified gate. Require actual test evidence and check state."},
    {"stage": "evaluate", "tools": [
        "run_submit_evaluation_plan", "run_submit_external_review", "run_status",
        "promote_from_github"],
     "rule": "Honor pauses, authenticated reviewer separation and release gates. Never auto-merge or auto-promote."},
)
SHELL_EXCEPTIONS = (
    "MCP is unavailable or returns an unsupported operation",
    "read-only diagnostics that have no equivalent Outer Loop MCP tool",
    "explicitly owner-authorized operational repair or deployment",
)


def principal_contract() -> dict[str, Any]:
    """Return the exact, current preferred tool route; read-only."""
    return {
        "schema_version": "principal-operating-contract.v2",
        "priority": "outer-loop MCP first; AI-device-shell is an exception",
        "stages": [dict(s) for s in STAGES],
        "shell_exceptions": list(SHELL_EXCEPTIONS),
        "approval_boundary": (
            "Planning, catalog search and thread evidence may precede approval; "
            "enqueue, production edits, merge, deployment and promotion may not."
        ),
        "plannotator": (
            "One registered project thread from intake through acceptance. "
            "Use verified preview attachments and explicit gaps for every requested category. "
            "Plannotator is not the CAS or executor evidence store."
        ),
        "owner_authorization": (
            "Persistent Owner authorization: read outer_loop/OWNER_APPROVAL_WORKFLOW.md instead of reconstructing key generation, signing "
            "scripts or SCP steps. Prepare the project, frozen manifest and UNSIGNED policy; show scope, gate commands, budget and the exact "
            "canonical policy SHA-256 for ONE Owner decision; stop at OWNER_SIGNATURE_REQUIRED and show only the one-line "
            "Mac standalone `python3 ~/owner_approve.py approve --project <id> --sha256 <hash>` command; the Owner Mac "
            "must NEVER clone or install the factory repository. The legacy owner_approval_workflow_v1 approve command "
            "is for repository-enabled workstations only, not this Mac. The enrolled Owner key is reused; never "
            "generate, hold or use an Owner private key; never run or script the approve command; never edit frozen criteria or expand scope. "
            "Before activation verify policy.signed.json and compare owner.pub's fingerprint "
            "(`python -m outer_loop.autonomy_owner_v1 fingerprint --pubkey ...`) with the Owner-stated value; a mismatch is a STOP. "
            "Then resume the same approved project automatically; each new project needs a fresh explicit approval."
        ),
        "project_policy_activation": (
            "After one-time service migration described in outer_loop/PROJECT_POLICY_REGISTRY.md, "
            "signed policies are resolved by project from OUTER_LOOP_AUTONOMY_POLICY_DIR in both "
            "daemon and worker. Do not edit project-specific systemd drop-ins or restart the "
            "worker for each new project. The Owner signs each new exact policy on the trusted "
            "Mac. Never turn on autonomy from a Principal instruction alone."
        ),
        "canonical_dispatch": (
            "For an Owner-approved project whose frozen run-N waits at await_inner_loop, do NOT write or copy a project-specific launch.py. Use the single "
            "versioned shell fallback `python -m outer_loop.principal_approved_dispatch_v1 --base-dir <base> --request <request.json> --check` and then `--enqueue` "
            "(see docs/CANONICAL_PRINCIPAL_DISPATCH_V1.md); run it from an aipc session whose environment mirrors the worker (strict guards, executor/goal flags, "
            "sandbox, policy dir, trusted Owner key) and never set those flags inside the command or in mcp-ssh.sh. Prefer an authenticated HTTP MCP "
            "factory-builder enqueue when available. Bind one BMAD playbook only when justified; otherwise use native Claude methodology. Both require real role/evidence receipts "
            "(otherwise it stops at NO_METHODOLOGY_RECEIPT). Keep four trust boundaries distinct and never claim one proves another: authorized local shell "
            "dispatch, authenticated MCP factory-builder identity, human Owner signature, independent external reviewer. The command validates the signed "
            "policy, frozen files, run state and budget; it grants no review, merge or promotion."
        ),
        "corrective_dispatch": (
            "For an Owner-authorized correction after a self-PASS with missing methodology "
            "or approval-reference evidence, use the same canonical dispatcher with "
            "run_id='run-N-aK' and target_run_id='run-N'. A signed project-wide repair "
            "budget must cover K; the dispatcher atomically reserves it and the daemon "
            "recovers any claim-without-enqueue. Existing worktree and evidence are "
            "never overwritten; all reviews and deterministic gates remain mandatory."
        ),
        "review_regression_candidates": (
            "For a genuine internal review defect such as INV-001 reservation ID overflow, "
            "record one evidence-backed proposed regression via review_regression_candidates_v1, "
            "referencing the real review event file and reviewed commit. Do not claim the candidate "
            "is an independently verified finding or an executed test. Existing FIES learning "
            "eligibility still needs authenticated independent review; do not auto-promote."
        ),
        "goal_delegation": (
            "executor-goal-contract.v1 binds declared North Star, task spec, manifest, "
            "owner approval and Plannotator thread; hashes/refs are not authenticated "
            "by prompt text. Once OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1=1 every delegated "
            "Claude Code job requires a goal contract; native /goal is a session-scoped "
            "self-completion loop, never an independent factory gate. "
            "Existing sandbox, owner authorization and reviewer constraints apply."
        ),
        "execution_boundary": (
            "Executor SELF_EVALUATED_PASS is not a factory acceptance gate. "
            "Factory evaluation and independent review remain separate."
        ),
        "notes": (
            "Contract is guidance to be placed in Claude Desktop Project instructions; "
            "it is not a server-side policy enforcement mechanism."
        ),
    }


def summarize_stage(run_status: dict[str, Any] | None, job_status: dict[str, Any] | None) -> dict[str, Any]:
    """No side effects: identify the next supported transition and missing proof."""
    run = run_status or {}
    job = job_status or {}
    phase = str(run.get("phase") or "uninitialized")
    queue = str(job.get("queue_state") or "not_enqueued")
    answer = {"run_phase": phase, "executor_queue": queue,
              "ready_to_delegate": False, "next": "", "blockers": []}
    if phase == "uninitialized":
        answer["next"] = "init_project / task spec / run_start"
        answer["blockers"].append("factory run has not been verified")
    elif phase == "awaiting_harness":
        if queue == "not_enqueued":
            answer["next"] = "obtain owner approval, then executor_vnext_enqueue"
            answer["blockers"].append("owner approval and approved manifest are not verified")
        elif queue in ("queued", "running"):
            answer["next"] = "poll executor_vnext_status and await evidence"
        else:
            answer["next"] = "validate gate and use executor_vnext_lifecycle_handoff"
            answer["blockers"].append("real test gate receipt and worktree commit required")
    elif phase == "awaiting_evaluation_plan":
        answer["next"] = "run_submit_evaluation_plan with frozen criteria"
    elif phase == "finished":
        answer["next"] = "review recorded outcome; do not infer merge authorization"
    else:
        answer["next"] = "follow run_status.next_action and existing gates"
    return answer
