"""
Graph nodes, v2. Compared to v1: no Persona Actor, no separate
Outcome/Process judges -- `evaluate` calls one injectable
`evaluation_runner` and gets back a flat list of per-criterion findings.
The gate is "all findings pass," full stop.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import ValidationError

from . import git_ops, observability, plan_executor, rails
from .evaluation_runner import run_promptfoo_eval
from .llm import InvalidAgenticOutput, call_json_validated, get_llm
from .prompts import SPEC_DELTA_TRANSLATOR
from .rubric_renderer import (
    LIVE_ARTIFACT_INSTRUCTION_TEMPLATE,
    render_eval_context,
    render_live_artifact_context,
    lessons_for_criteria,
    render_promptfoo_config,
)
from .state import ElicitationOutput, EvaluationFinding


def _llm_kwargs(config: RunnableConfig) -> dict[str, Any]:
    configurable = config.get("configurable") or {}
    kwargs: dict[str, Any] = {"callbacks": configurable.get("langfuse_callbacks") or []}
    if configurable.get("llm_provider"):
        kwargs["provider"] = configurable["llm_provider"]
    if configurable.get("llm_model"):
        kwargs["model"] = configurable["llm_model"]
    return kwargs


def _evaluation_runner(config: RunnableConfig):
    configurable = config.get("configurable") or {}
    return configurable.get("evaluation_runner") or run_promptfoo_eval


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_criterion_id(existing: list[dict]) -> str:
    n = len(existing) + 1
    return f"ac-{n}"


# ---------------------------------------------------------------------------
# Entry / run preparation
#
# North star and elicitation (the "grey nodes" from the flow diagram) no
# longer happen inside this graph at all -- they're a separate,
# earlier step in backlog_graph.py's own graph, run before any worktree
# exists, producing a pool of drafted, immutable BacklogEntry records. By
# the time start_run() cuts a worktree and invokes this graph, a human has
# already selected which backlog entry this run is for; prepare_run's job
# is purely deterministic -- no interrupt, no LLM, nothing left to
# validate at a boundary -- turning that selection into this run's
# task_spec v1 plus a frozen snapshot of the project's north star and
# persona pool as of right now.
# ---------------------------------------------------------------------------

def prepare_run(state: dict, config: RunnableConfig) -> dict:
    """Deterministic, runs once at the start of every run, no interrupt.
    `state["backlog_entry"]` is set by graph.start_run(...) itself (it
    already had to read the backlog entry off disk to cut the worktree
    correctly), so this node's only job is the write: assign this run's
    task_spec_id/version, and commit run_meta.json + task_spec.json --
    the same files await_elicitation used to write by hand, just derived
    from an already-drafted, already-validated backlog entry instead of a
    fresh interrupt()/resume.

    promptfoo.config.yaml is only rendered/committed here when
    evaluation_plan_enabled is off (--disable-evaluation-plan; the
    stage is on by default as of v3) -- see the module docstring's note
    on evaluate() becoming a router. When the plan stage is on, there's
    nothing useful to render yet: which
    criteria even need a promptfoo config isn't known until
    await_evaluation_plan has run, so evaluate() renders a scoped config
    itself, at evaluate-time, only for what's left after the plan routes
    everything else away."""
    backlog_entry = state["backlog_entry"]
    workspace_path = Path(state["workspace_path"])
    plan_enabled = bool(state.get("evaluation_plan_enabled"))

    north_star_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/north_star.json")
    personas_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/personas.json")
    north_star = json.loads(north_star_raw)["north_star"] if north_star_raw else ""
    personas = json.loads(personas_raw) if personas_raw else []

    task_spec = {
        "task_spec_id": f"{state['project_id']}-run{state['run_number']}-v1",
        "version": 1,
        "source": "elicitation",
        "objective_summary": backlog_entry["objective_summary"],
        "acceptance_criteria": backlog_entry["acceptance_criteria"],
        "confidence": backlog_entry["confidence"],
        "parent_spec_id": None,
        "backlog_id": backlog_entry["task_spec_id"],
    }

    # This run's own frozen record of what it was asked to do -- the
    # north star + persona pool as they stood right now, persisted
    # alongside the spec they produced rather than living only in the
    # LangGraph checkpointer. See the design note in README.md ("where
    # outer-loop artifacts live").
    run_meta = {
        "project_id": state["project_id"],
        "run_number": state["run_number"],
        "run_branch": state["run_branch"],
        "north_star": north_star,
        "personas": personas,
        "backlog_id": backlog_entry["task_spec_id"],
        "started_at": _now(),
    }

    worktree_path = Path(state["worktree_path"])
    files_to_commit = {
        "run_meta.json": git_ops.dump_json(run_meta),
        "task_spec.json": git_ops.dump_json(task_spec),
    }
    if not plan_enabled:
        files_to_commit["promptfoo.config.yaml"] = render_promptfoo_config(
            task_spec["acceptance_criteria"],
            worktree_path,
            task_spec_id=task_spec["task_spec_id"],
            objective_summary=task_spec["objective_summary"],
        )
    commit_sha = git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        files_to_commit,
        message=f"outer-loop: run start from backlog entry {backlog_entry['task_spec_id']}",
    )

    return {
        "run_base_sha": commit_sha,
        "north_star": north_star,
        "personas": personas,
        "task_spec": task_spec,
        "outer_loop_commit_sha": commit_sha,
    }


# ---------------------------------------------------------------------------
# Handoff / resume
# ---------------------------------------------------------------------------

def await_inner_loop(state: dict, config: RunnableConfig) -> dict:
    """Pauses here. Resuming is always a deliberate, manual
    Command(resume=<submission dict>) call -- no timeout, nothing
    auto-advances this."""
    submission = interrupt(
        {
            "stage": "await_inner_loop",
            "task_spec": state["task_spec"],
            "worktree_path": state["worktree_path"],
            "run_branch": state["run_branch"],
        }
    )
    return {"submission": submission}


def route_after_inner_loop(state: dict) -> str:
    return "check_precondition"


# ---------------------------------------------------------------------------
# Precondition check (deterministic)
# ---------------------------------------------------------------------------

def check_precondition(state: dict, config: RunnableConfig) -> dict:
    worktree_path = Path(state["worktree_path"])

    try:
        # Re-drive safety: if a previous attempt of THIS node was cut off after committing its own outputs, accept exactly
        # those (submission.json with the recorded submission's content; EVAL_CONTEXT.md is regenerated below).
        git_ops.verify_outer_loop_untampered(
            worktree_path, state["outer_loop_commit_sha"],
            allow={".outer_loop/submission.json": git_ops.dump_json(state["submission"]), ".outer_loop/EVAL_CONTEXT.md": None})
    except git_ops.OuterLoopTamperDetected as exc:
        return {
            "precondition_status": "failed",
            "escalation": {
                "trigger_reason": "outer_loop_directory_tamper",
                "context": {"detail": str(exc)},
            },
        }

    # .outer_loop/ is confirmed untampered as of the harness's commit --
    # safe to record what was submitted. This commit becomes the new
    # tamper-check baseline for the rest of this run.
    submission_commit_sha = git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        {"submission.json": git_ops.dump_json(state["submission"])},
        message="outer-loop: record submission",
    )

    ok, reason = git_ops.check_makefile_precondition(worktree_path)
    if ok:
        # Deterministic, run once per resume (so a retry's own new
        # dependencies get picked up too) -- never assumed to already be
        # set up, same reasoning create_run's fresh git worktree already
        # forces on everything else. See git_ops.run_makefile_install's
        # docstring.
        base_dir = Path((config.get("configurable") or {}).get("base_dir", "."))
        project_env = git_ops.load_project_env(base_dir, state["project_id"])
        ok, reason = git_ops.run_makefile_install(worktree_path, env=project_env)
    from .runtime_guardrails import mode
    if ok and (mode() == "strict" or os.environ.get("OUTER_LOOP_VERIFY_MAKE_TEST") == "1"):
        # Evidence gate (Level 7 plan, Gate 0): the judge never sees a
        # build that does not pass its own `make test`. Opt-in because it
        # changes what counts as a runnable submission; turn it on once the
        # project Makefiles are known to have a meaningful test target.
        ok, reason = git_ops.run_makefile_test(worktree_path, env=git_ops.load_project_env(
            Path((config.get("configurable") or {}).get("base_dir", ".")), state["project_id"]))
    if ok:
        # Same "run once, deterministically, right after install"
        # treatment as make install itself -- see git_ops.
        # generate_repo_digest's docstring for why a failure here fails
        # the precondition outright rather than degrading silently: the
        # rubric templates tell the grading agent to rely on this file
        # instead of scanning the repo itself, so a missing digest would
        # leave it worse off than never having this feature at all.
        try:
            digest = git_ops.generate_repo_digest(worktree_path)
            git_ops.write_and_commit_outer_loop_files(
                worktree_path,
                {"EVAL_CONTEXT.md": render_eval_context(digest)},
                message="outer-loop: generate EVAL_CONTEXT.md (repo digest)",
            )
        except RuntimeError as exc:
            ok, reason = False, str(exc)
    return {
        "precondition_status": "passed" if ok else "failed",
        "precondition_fail_reason": None if ok else reason,
        "outer_loop_commit_sha": submission_commit_sha,
    }


def route_after_precondition(state: dict) -> str:
    if state.get("escalation"):
        return "escalate"
    if state["precondition_status"] != "passed":
        from .runtime_guardrails import mode
        return "escalate" if mode() == "strict" else "translate_spec_delta"
    from .runtime_guardrails import mode
    if mode() == "strict":
        return "await_external_review"
    return "await_evaluation_plan" if state.get("evaluation_plan_enabled") else "evaluate"


# ---------------------------------------------------------------------------
# Evaluation-plan compile (on by default as of v3; --disable-evaluation-plan
# opts back out) -- an interrupt-shaped stage, same manual/no-timeout
# shape as await_inner_loop, sitting
# between check_precondition and evaluate. Investigates the artifact once
# and maps each acceptance criterion to a concrete, cheaper way to check
# it than always spawning a full sandboxed coding-agent harness. See
# outer_loop_golden_set_design.md and outer_loop_evaluation_plan_harness_
# prompt.md for the fuller design and the prompt handed to whatever
# harness/human does the actual investigating during the pause.
#
# Node naming mirrors await_inner_loop: the node/function is named for
# the pause point (await_evaluation_plan), even though the work that
# happens during that pause is described elsewhere as
# "compile_evaluation_plan" -- the box label, not the function name.
# ---------------------------------------------------------------------------

def await_evaluation_plan(state: dict, config: RunnableConfig) -> dict:
    """Pauses here. Resuming is always a deliberate, manual
    Command(resume=<EvaluationPlan dict>) call -- no timeout, same as
    await_inner_loop. Committing the plan into .outer_loop/ is this
    node's job, not the harness's -- mirrors how check_precondition, not
    the inner-loop harness, is what commits submission.json."""
    plan = interrupt(
        {
            "stage": "await_evaluation_plan",
            "task_spec": state["task_spec"],
            "worktree_path": state["worktree_path"],
            "run_branch": state["run_branch"],
        }
    )
    worktree_path = Path(state["worktree_path"])
    commit_sha = git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        {"evaluation_plan.json": git_ops.dump_json(plan)},
        message="outer-loop: record evaluation plan",
    )
    return {"evaluation_plan": plan, "outer_loop_commit_sha": commit_sha}


# ---------------------------------------------------------------------------
# Strict-mode approved-client review handoff (no Ubuntu LLM process)
# ---------------------------------------------------------------------------

def await_external_review(state: dict, config: RunnableConfig) -> dict:
    """Pause for a distinct human/cloud-client auditor, not legacy Promptfoo.

    The reviewer must inspect the *submitted* artifact SHA and the frozen
    criteria. No side effects precede interrupt(), so resumes are safe.
    Session and evidence IDs are attestations, NOT independently authenticated.
    """
    from .runtime_guardrails import mode
    if mode() != "strict":
        raise ValueError("external review stage requires strict runtime mode")
    submitted = state.get("submission") or {}
    receipt = interrupt({
        "stage": "await_external_review",
        "project_id": state["project_id"],
        "run_number": state["run_number"],
        "artifact_commit_sha": submitted.get("commit_sha"),
        "builder_actor": submitted.get("builder_session_id") or submitted.get("harness_used"),
        "acceptance_criteria": state["task_spec"]["acceptance_criteria"],
        "worktree_path": state["worktree_path"],
    })
    findings = list(receipt["findings"])
    by_id = {c["id"]: c for c in state["task_spec"]["acceptance_criteria"]}
    for finding in findings:
        criterion = by_id[finding["acceptance_criterion_id"]]
        finding["persona_id"] = criterion["persona_id"]
        finding["commit_sha"] = submitted["commit_sha"]
        finding["grading_provider"] = "approved-client:external-review"
        finding["statement"] = criterion["statement"]
    worktree_path = Path(state["worktree_path"])
    git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        {"external_review_receipt.json": git_ops.dump_json(receipt)},
        message="outer-loop: record strict external-review evidence",
    )
    return {"external_findings": findings, "external_review_receipt": receipt}


# ---------------------------------------------------------------------------
# Evaluation (agentic -- spawned harness, via promptfoo agent-rubric --
# or, once an evaluation_plan exists, a router: each criterion resolves
# via the cheapest method its plan entry names, and only what's left over
# still goes through the full agent-rubric pass below)
# ---------------------------------------------------------------------------

def evaluate(state: dict, config: RunnableConfig) -> dict:
    worktree_path = Path(state["worktree_path"])
    from .runtime_guardrails import mode
    if mode() == "strict":
        if not state.get("external_findings"):
            raise ValueError("strict evaluation requires external-review findings")
        result = _record_findings(worktree_path, state["external_findings"])
        if "evaluation_findings" not in result:
            return result
        from .intelligence.store import FIESStore
        base_dir = Path((config.get("configurable") or {}).get("base_dir", "."))
        receipt = state["external_review_receipt"]
        submitted = state.get("submission") or {}
        FIESStore(base_dir).record_event(
            "outer_loop.external_review_completed",
            {
                "artifact_commit_sha": submitted["commit_sha"],
                "builder_session_id": submitted["builder_session_id"],
                "workflow_receipt": submitted["workflow_receipt"],
                "reviewer_session_id": receipt["reviewer_session_id"],
                "review_evidence_ref": receipt["review_evidence_ref"],
                "findings": [
                    {"criterion": f["acceptance_criterion_id"], "passed": f["pass"]}
                    for f in result["evaluation_findings"]
                ],
            },
            project_id=state["project_id"],
            run_id=f'{state["project_id"]}/run-{state["run_number"]}',
            artifact_id=submitted["commit_sha"],
        )
        if not _gate_passed(result["evaluation_findings"]):
            # Record WHY it escalated; otherwise escalation.json is just {}.
            result["escalation"] = {
                "trigger_reason": "strict_external_review_failed",
                "context": {
                    "artifact_commit_sha": submitted["commit_sha"],
                    "failed_criteria": [f["acceptance_criterion_id"] for f in result["evaluation_findings"] if not f["pass"]],
                    "review_evidence_ref": receipt["review_evidence_ref"],
                },
            }
        return result
    plan = state.get("evaluation_plan")
    acceptance_criteria = state["task_spec"]["acceptance_criteria"]
    # The exact artifact version every finding from this call is about --
    # see EvaluationFinding.commit_sha's docstring. Stamped after the
    # router below rather than threaded through each resolver, so
    # plan_executor stays generic (it already sets its own grading_
    # provider per method; this is the one field every path shares).
    submission_commit_sha = (state.get("submission") or {}).get("commit_sha")
    base_dir = Path((config.get("configurable") or {}).get("base_dir", "."))
    project_env = git_ops.load_project_env(base_dir, state["project_id"])
    # Same self-contained-record rationale as commit_sha above -- see
    # EvaluationFinding.statement's docstring.
    stmt_by_id = {c["id"]: c["statement"] for c in acceptance_criteria}

    if not plan:
        # Unchanged legacy path: no plan exists (--disable-evaluation-plan
        # was passed, or this call simply hasn't reached that stage yet)
        # -- every criterion goes through a full agent-rubric pass,
        # exactly as before this router existed.
        raw_findings = _evaluation_runner(config)(worktree_path, env=project_env)
        for f in raw_findings:
            f.setdefault("commit_sha", submission_commit_sha)
            f.setdefault("statement", stmt_by_id.get(f["acceptance_criterion_id"]))
        return _record_findings(worktree_path, raw_findings)

    plan_by_check_id = {c["check_id"]: c for c in plan.get("criteria", [])}
    resolved: list[dict] = []
    remaining_batched: list[dict] = []
    remaining_live_artifact: list[tuple[dict, dict]] = []
    for criterion in acceptance_criteria:
        entry = plan_by_check_id.get(criterion["id"])
        finding = None
        if entry is not None:
            finding = plan_executor.resolve_via_plan(criterion, entry, worktree_path, config)
        # A missing plan entry, and a narrow check that couldn't produce
        # a trustworthy answer, both fall through the same as
        # method="use-live-artifact" always does -- but use-live-artifact
        # itself now gets its own isolated per-criterion cycle below
        # rather than joining the ordinary batched remainder, since it's
        # the one method where a fresh, deterministic reset actually
        # matters (see the live-artifact loop's own comment).
        if finding is not None:
            resolved.append(finding)
        elif entry is not None and entry.get("method") == "use-live-artifact":
            remaining_live_artifact.append((criterion, entry))
        else:
            remaining_batched.append(criterion)

    raw_findings = list(resolved)
    if remaining_batched:
        # Render a config scoped to only what the plan didn't resolve --
        # this is the promptfoo.config.yaml that prepare_run deliberately
        # skipped when the plan stage is enabled (see prepare_run).
        config_yaml = render_promptfoo_config(
            remaining_batched,
            worktree_path,
            task_spec_id=state["task_spec"]["task_spec_id"],
            objective_summary=state["task_spec"]["objective_summary"],
            lessons=lessons_for_criteria(config, worktree_path, remaining_batched),
        )
        git_ops.write_and_commit_outer_loop_files(
            worktree_path,
            {"promptfoo.config.yaml": config_yaml},
            message="outer-loop: render evaluation config (plan-routed remainder)",
        )
        raw_findings += _evaluation_runner(config)(worktree_path, env=project_env)

    if remaining_live_artifact:
        raw_findings += _evaluate_live_artifact_criteria(
            remaining_live_artifact,
            worktree_path,
            config,
            task_spec_id=state["task_spec"]["task_spec_id"],
            project_env=project_env,
        )

    for f in raw_findings:
        f.setdefault("commit_sha", submission_commit_sha)
        f.setdefault("statement", stmt_by_id.get(f["acceptance_criterion_id"]))

    return _record_findings(worktree_path, raw_findings)


def _evaluate_live_artifact_criteria(
    pairs: list[tuple[dict, dict]],
    worktree_path: Path,
    config: RunnableConfig,
    *,
    task_spec_id: str,
    project_env: dict,
) -> list[dict]:
    """Full per-criterion isolation for method="use-live-artifact":
    outer_loop itself starts a fresh instance of the artifact, waits for
    it to report ready, runs exactly one criterion's promptfoo call
    against it, then tears it down -- sequentially, one criterion at a
    time, never overlapping. This has to live outside any single
    promptfoo eval invocation, since a batched call is opaque to
    outer_loop once started (promptfoo owns its own internal scheduling;
    there's no mid-run hook to reset anything between two tests in the
    same call) -- see outer_loop_golden_set_design.md and the evaluation-
    plan harness prompts for the fuller rationale. A leaked or half-up
    artifact from one criterion is exactly the kind of cross-criterion
    contamination this design exists to rule out.

    A criterion whose artifact never reports ready doesn't get a full
    pass fabricated for it -- it's recorded as a failing finding with the
    readiness failure as its reason, same "don't guess" discipline as
    plan_executor's own narrow checks. `make stop` still runs afterward
    either way, best-effort, so a failed startup doesn't leak a process."""
    findings: list[dict] = []
    for criterion, plan_entry in pairs:
        process = git_ops.start_live_artifact(worktree_path, env=project_env)
        ready_ok, ready_detail = git_ops.wait_live_artifact_ready(worktree_path, env=project_env)

        if ready_ok:
            git_ops.write_and_commit_outer_loop_files(
                worktree_path,
                {
                    "LIVE_ARTIFACT.md": render_live_artifact_context(
                        ready_detail,
                        location=plan_entry.get("location", ""),
                        verification_notes=plan_entry.get("verification_notes", ""),
                    )
                },
                message=f"outer-loop: live-artifact context for {criterion['id']}",
            )
            config_yaml = render_promptfoo_config(
                [criterion],
                worktree_path,
                task_spec_id=task_spec_id,
                objective_summary=f"live-artifact check: {criterion['id']}",
                instruction_template=LIVE_ARTIFACT_INSTRUCTION_TEMPLATE,
                lessons=lessons_for_criteria(config, worktree_path, [criterion]),
            )
            git_ops.write_and_commit_outer_loop_files(
                worktree_path,
                {"promptfoo.config.yaml": config_yaml},
                message=f"outer-loop: render evaluation config (live-artifact: {criterion['id']})",
            )
            findings += _evaluation_runner(config)(worktree_path, env=project_env)
        else:
            findings.append(
                {
                    "acceptance_criterion_id": criterion["id"],
                    "persona_id": criterion["persona_id"],
                    "grading_provider": "outer-loop:live-artifact-lifecycle",
                    "pass": False,
                    "score": 0.0,
                    "reason": f"live artifact did not become ready: {ready_detail}",
                }
            )

        git_ops.stop_live_artifact(worktree_path, process=process, env=project_env)

    return findings


def _record_findings(worktree_path: Path, raw_findings: list[dict]) -> dict:
    try:
        validated = [EvaluationFinding(**f) for f in raw_findings]
    except (ValidationError, TypeError) as exc:
        return {
            "escalation": {
                "trigger_reason": "evaluation_output_invalid",
                "context": {"detail": str(exc), "raw": raw_findings},
            }
        }

    findings = [f.model_dump(by_alias=True) for f in validated]
    commit_sha = git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        {"evaluation_findings.json": git_ops.dump_json(findings)},
        message="outer-loop: record evaluation findings",
    )
    return {"evaluation_findings": findings, "outer_loop_commit_sha": commit_sha}


def _gate_passed(findings: list[dict]) -> bool:
    return bool(findings) and all(f["pass"] for f in findings)


def route_after_evaluation(state: dict) -> str:
    if state.get("escalation"):
        return "escalate"
    if _gate_passed(state["evaluation_findings"]):
        return "promote"
    from .runtime_guardrails import mode
    return "escalate" if mode() == "strict" else "translate_spec_delta"


# ---------------------------------------------------------------------------
# Spec-delta translation
# ---------------------------------------------------------------------------

def translate_spec_delta(state: dict, config: RunnableConfig) -> dict:
    from .runtime_guardrails import mode
    if mode() == "strict":
        return {"escalation": {"trigger_reason": "strict_manual_repair_required", "context": {"stage": "translate_spec_delta"}}}
    current_spec = state["task_spec"]

    if state.get("precondition_status") == "failed" and not state.get("escalation"):
        gaps = [{"reason": state["precondition_fail_reason"], "source": "structural_precondition_failure"}]
        origin = "structural_precondition_failure"
    else:
        failed = [f for f in state["evaluation_findings"] if not f["pass"]]
        gaps = failed
        origin = "evaluation_run"

    llm = get_llm(**_llm_kwargs(config))
    prompt = SPEC_DELTA_TRANSLATOR.format(
        current_task_spec_json=json.dumps(current_spec, indent=2),
        gaps_json=json.dumps(gaps, indent=2),
    )
    try:
        validated = call_json_validated(llm, prompt, ElicitationOutput)
    except InvalidAgenticOutput as exc:
        return {
            "escalation": {
                "trigger_reason": "spec_delta_output_invalid",
                "context": {"detail": str(exc), "raw": exc.last_raw, "origin": origin},
            }
        }

    acceptance_criteria = [c.model_dump() for c in validated.acceptance_criteria]
    structural_present = any(c["classification"] == "structural" for c in acceptance_criteria)
    if not structural_present:
        return {
            "escalation": {
                "trigger_reason": "stylistic_only_spec_delta",
                "context": {"origin": origin, "gaps": gaps},
            }
        }

    new_version = current_spec["version"] + 1
    new_spec = {
        "task_spec_id": f"{state['project_id']}-run{state['run_number']}-v{new_version}",
        "version": new_version,
        "source": "structural_precondition_failure" if origin == "structural_precondition_failure" else "evaluation_feedback",
        "objective_summary": validated.objective_summary,
        "acceptance_criteria": acceptance_criteria,
        "confidence": validated.confidence,
        "parent_spec_id": current_spec["task_spec_id"],
    }

    worktree_path = Path(state["worktree_path"])
    files_to_commit = {"task_spec.json": git_ops.dump_json(new_spec)}
    if not state.get("evaluation_plan_enabled"):
        # Same reasoning as prepare_run: only render eagerly when the
        # plan stage is off. When it's on, the new criteria get a fresh
        # plan compiled against them (route_after_precondition sends
        # every retry back through await_evaluation_plan, same as any
        # first pass), so there's nothing useful to render yet here.
        files_to_commit["promptfoo.config.yaml"] = render_promptfoo_config(
            acceptance_criteria,
            worktree_path,
            task_spec_id=new_spec["task_spec_id"],
            objective_summary=new_spec["objective_summary"],
        )
    commit_sha = git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        files_to_commit,
        message=f"outer-loop: spec delta v{new_version} ({origin})",
    )

    return {
        "task_spec": new_spec,
        "outer_loop_commit_sha": commit_sha,
        "submission": None,
        "precondition_status": None,
        "precondition_fail_reason": None,
        "evaluation_findings": None,
        # Stale plan was compiled against the previous version's
        # criteria -- cleared so evaluate() can't accidentally reuse it
        # if evaluation_plan_enabled is ever toggled mid-run (it isn't,
        # today, but this keeps state honest either way).
        "evaluation_plan": None,
    }


def route_after_translation(state: dict) -> str:
    return "escalate" if state.get("escalation") else "await_inner_loop"


# ---------------------------------------------------------------------------
# Promotion / escalation
# ---------------------------------------------------------------------------

def _rails_finish(base_dir: Path, state: dict, outcome: str, detail: str = "") -> None:
    """Terminal-node hook for the Gate 0 rails: free the run lock, feed the
    circuit breaker, score the trace. Never allowed to break a promotion
    or escalation that already happened -- failures here are swallowed."""
    try:
        rails.release_run(
            base_dir, state["project_id"], outcome=outcome, detail=detail, run_number=state.get("run_number")
        )
    except Exception:  # noqa: bookkeeping must not undo a recorded outcome
        pass
    try:
        observability.score_run_outcome(state["project_id"], state.get("run_number"), outcome, detail)
    except Exception:  # noqa
        pass


def _capture_run_learning(
    state: dict, base_dir: Path, *, verification: str, promoted_sha: str | None = None
) -> dict | None:
    """Build one run-linked receipt. Fully contained and inert when disabled.

    Returns None when disabled (no git or state access at all); never raises.
    """
    try:
        from . import learning_evidence

        if learning_evidence.mode() == "disabled":
            return None
        workspace = Path(state["workspace_path"])
        head_sha = promoted_sha or (state.get("submission") or {}).get("commit_sha")
        if not head_sha:
            head_sha = git_ops.run_git(["rev-parse", "master"], cwd=workspace)
        if promoted_sha:
            try:
                base_sha = git_ops.run_git(["rev-parse", f"{promoted_sha}^1"], cwd=workspace)
            except RuntimeError:
                base_sha = None
        else:
            base_sha = git_ops.run_git(["rev-parse", "master"], cwd=workspace)
        criteria = (state.get("task_spec") or {}).get("acceptance_criteria") or []
        criteria_hash = learning_evidence.sha256_text(learning_evidence.canonical_json(criteria))
        review = state.get("external_review_receipt") or {}
        # Only the server-bound key counts; a caller-supplied label never does.
        authenticated = review.get("_authenticated_reviewer_client_id")
        independence = "verified" if authenticated else ("pending" if review else "not_run")
        evidence_ref = review.get("review_evidence_ref")
        evaluator = None
        if review:
            evaluator = {
                "identity": authenticated or _sanitize_reviewer_label(review.get("reviewer_actor")),
                "evidence_ref": "review:" + learning_evidence.sha256_text(str(evidence_ref or "not-supplied")),
            }
        grounded = []
        for finding in state.get("evaluation_findings") or []:
            if finding.get("pass") is False:
                # Never independently attributed here: independence comes only from the
                # authenticated reviewer attach path.
                grounded.append({
                    "kind": "verified_defect",
                    "evidence_ref": "review:" + learning_evidence.sha256_text(str(finding.get("evidence_ref") or finding)),
                    "summary": str(finding.get("reason") or "evaluation finding")[:300],
                    "source": "internal-evaluation",
                    "independently_attributed": False,
                })
        created_at = (state.get("submission") or {}).get("submitted_at")
        return learning_evidence.capture_if_enabled(
            base_dir,
            project_id=state["project_id"],
            source_kind="run",
            source_id=f"{state['project_id']}/run-{state['run_number']}",
            milestone_kind="full_run_promoted" if verification == "pass" else "full_run_escalated",
            base_sha=base_sha,
            head_sha=head_sha,
            verification=verification,
            independent_review=independence,
            task_spec_id=(state.get("task_spec") or {}).get("task_spec_id"),
            acceptance_criteria_ref="sha256:" + criteria_hash,
            test_evidence_refs=[],
            evaluation_refs=["file:.outer_loop/evaluation_findings.json"] if state.get("evaluation_findings") else [],
            provenance_hashes={"acceptance_criteria": criteria_hash},
            evaluator=evaluator,
            grounded_findings=grounded,
            created_at=created_at,
        )
    except Exception as exc:  # noqa: learning capture must never affect delivery
        try:
            from . import learning_evidence as _le
            return _le.failure_result(exc, type_only=True)
        except Exception:  # noqa
            return {"mode": "unknown", "status": "recording_failed", "recorded": False, "error": type(exc).__name__}


def promote(state: dict, config: RunnableConfig) -> dict:
    worktree_path = Path(state["worktree_path"])
    # Owner-signed merge policy (flag OFF => no-op). Raises before any commit or merge.
    merge_target = state["run_branch"]
    if os.environ.get("OUTER_LOOP_AUTONOMY_MERGE_POLICY_REQUIRED") == "1":
        from . import autonomy_controller_v1, autonomy_policy_v1
        try:
            auth = autonomy_controller_v1.require_merge_policy(
                state, Path((config.get("configurable") or {})["base_dir"]))
        except autonomy_policy_v1.PolicyDenied as exc:
            # Fail closed AND terminal: nothing merges, the run lock is released, the Principal is told why.
            _rails_finish(Path((config.get("configurable") or {})["base_dir"]), state, "escalated", detail=exc.code)
            return {"outcome": "escalated", "escalation": {"trigger_reason": "merge_policy_denied",
                                                           "context": {"code": exc.code, "detail": exc.message}}}
        merge_target = auth["head_sha"]  # merge exactly the verified branch tip, not the mutable branch name
    # Record the outcome on the run branch itself, before it's merged, so
    # the fact of promotion (and when) travels with the branch's own
    # history rather than living only in the checkpointer.
    git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        {"outcome.json": git_ops.dump_json({"outcome": "promoted", "at": _now()})},
        message="outer-loop: record outcome (promoted)",
    )

    configurable = config.get("configurable") or {}
    base_dir = Path(configurable["base_dir"])
    commit_sha = git_ops.promote_run(base_dir, state["project_id"], merge_target)
    _rails_finish(base_dir, state, "promoted")  # release the run lock BEFORE optional learning capture
    result = {"outcome": "promoted", "promoted_commit_sha": commit_sha}
    learning = _capture_run_learning(state, base_dir, verification="pass", promoted_sha=commit_sha)
    if learning is not None:
        result["learning_evidence"] = learning
    return result


def _sanitize_reviewer_label(label: Any) -> str:
    import re

    cleaned = re.sub(r"[^A-Za-z0-9._:-]", "_", str(label or ""))[:80]
    return cleaned or "unverified-reviewer"


def escalate(state: dict, config: RunnableConfig) -> dict:
    worktree_path = Path(state["worktree_path"])
    git_ops.write_and_commit_outer_loop_files(
        worktree_path,
        {
            "escalation.json": git_ops.dump_json(state.get("escalation") or {}),
            "outcome.json": git_ops.dump_json({"outcome": "escalated", "at": _now()}),
        },
        message="outer-loop: record outcome (escalated)",
    )
    base_dir = Path((config.get("configurable") or {}).get("base_dir", "."))
    reason = (state.get("escalation") or {}).get("trigger_reason", "escalated")
    failed = state.get("precondition_status") == "failed" or any(
        isinstance(f, dict) and f.get("pass") is False for f in state.get("evaluation_findings") or [])
    verification = "fail" if failed else "unknown"
    _rails_finish(base_dir, state, "escalated", detail=str(reason))  # release the lock BEFORE capture
    result = {"outcome": "escalated"}
    learning = _capture_run_learning(state, base_dir, verification=verification)
    if learning is not None:
        result["learning_evidence"] = learning
    return result
