"""
The north-star audit graph -- project-scoped, separate from both the
per-run graph (graph.py) and the backlog-drafting graph
(backlog_graph.py). Checks a project's own promoted state against
NorthStar.acceptance_criteria: does the accumulated, merged-in work
actually hold up against the vision it's supposed to serve, not just
against whatever one task spec's own (narrower, translated) criteria
happened to say. See the blueprint's north-star audit section for the
fuller design rationale.

Reuses the exact same await_evaluation_plan -> evaluate mechanism the
per-run graph uses (plan_executor.resolve_via_plan, rubric_renderer.
render_promptfoo_config, evaluation_runner.run_promptfoo_eval) -- that
router doesn't know or care what kind of criterion it's routing, only
that it gets {id, persona_id, statement, classification} plus a
worktree_path to point a provider at. Here, master already IS the
accumulated artifact (every promote() merges into it), so there's no
multi-run stitching to do -- just a disposable checkout of it (see
git_ops.create_audit_worktree; never the project's own live workspace
checkout, since the grading agent gets sandbox_mode=
"danger-full-access" -- same reasoning a run's own worktree exists for).

    start_northstar_audit(...)   -- begins an audit against master's
                                     current HEAD. Requires NorthStar.
                                     acceptance_criteria to already exist
                                     (v3 structured north star -- see
                                     backlog_graph.update_north_star for
                                     how an older project moves onto
                                     that shape). Runs
                                     prepare_audit_environment, then
                                     resolve_plan_reuse (see below), which
                                     either proceeds straight to
                                     evaluate_northstar or pauses at
                                     await_northstar_plan.
    submit_northstar_plan(...)   -- the human's compiled EvaluationPlan
                                     for this audit (an empty criteria
                                     list is a legitimate way to say
                                     "just run a full pass on everything"
                                     -- same fallback semantics the
                                     per-run router already has).
                                     Resumes through await_cloud_findings
                                     (a second pause, only if the plan
                                     has method="use-cloud-browser"
                                     entries) to evaluate_northstar.
    submit_northstar_findings(...) -- an external grader's (a cloud
                                     Claude Code/Cowork session driving a
                                     real browser against the project's
                                     live artifact over the LAN --
                                     reachable only within this device's
                                     port-range firewall opening and only
                                     while `make run` has it up, see
                                     git_ops.start_live_artifact) verdicts
                                     for every criterion the active plan
                                     marked method="use-cloud-browser".
                                     See await_cloud_findings.

Before any of that, prepare_audit_environment runs once, deterministically
-- the audit worktree (git_ops.create_audit_worktree) is a bare, detached
checkout nothing has ever touched before, unlike a run's own worktree
(which almost always already got bootstrapped as a side effect of the
inner-loop harness's own dev/test cycle). It re-checks the same Makefile
contract nodes.check_precondition checks for a run (install/run/test
targets) and actually runs `make install` once, so the grading agent that
evaluate_northstar later spawns isn't the first thing to ever touch this
worktree's dependencies.

Right after that, resolve_plan_reuse decides whether this audit even
needs a human to compile a fresh plan. Every prior audit's final plan is
committed to workspace_path at .outer_loop/northstar_plan_latest.json (see
evaluate_northstar). If the artifact hasn't actually changed since that
plan's own source_commit (see git_ops.code_unchanged_since -- deliberately
not a raw commit-sha equality check against master's HEAD, since master
also carries outer-loop's own bookkeeping commits interleaved with actual
code merges, so two audits back to back with nothing promoted in between
would otherwise always look "moved"), the whole plan is still valid --
nothing has changed, so it's reused as-is and await_northstar_plan is
skipped entirely. If the artifact HAS changed, only entries the prior plan
marked `locked` (EvaluationPlanCriterion.locked) carry forward unchanged;
anything else -- unlocked, or new since the prior plan -- still needs a
human to look again, but await_northstar_plan's interrupt payload comes
pre-filled with the locked entries so the investigator isn't asked to
re-derive what's already settled, and a submission can't silently
override a locked entry for the same check_id (see await_northstar_plan).
If every current criterion turns out to have a locked prior entry, there's
nothing left to investigate even though master moved -- so that pause is
skipped too, straight to evaluate_northstar with the carried-forward plan
re-stamped to the new HEAD. This exists because nothing previously pinned
the "how" across audits at all: a different investigator (or the same one
on a different day) was free to check the same standing criterion a
different way every single audit, which makes audit-to-audit comparisons
mean less than they look like they mean -- a criterion "failing" between
two audits could just be a methodology change, not a real regression.

A failing finding auto-creates an Observation (backlog_graph.
log_observation) -- auto-*log* only, never an auto-drafted backlog
entry; turning one into a backlog entry stays a deliberate human step
through the ordinary `draft elicit` path, same as any other observation.

No escalate node here on purpose (unlike graph.py): this is a small,
mostly-straight-line graph, and the failure modes with no real "verdict"
to route on -- prepare_audit_environment failing, or the evaluator
producing invalid/malformed output -- are both recorded the same way,
as audits/<id>/error.json with evaluation_findings left None, visible
via get_northstar_audit_status -- not modeled as a state.Escalation,
which is about a specific run's retry loop, not a fitting shape here.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from . import backlog_graph as backlog_graph_mod, rails
from . import git_ops, plan_executor
from . import graph as graph_mod
from .evaluation_runner import run_promptfoo_eval
from .rubric_renderer import (
    LIVE_ARTIFACT_INSTRUCTION_TEMPLATE,
    render_eval_context,
    render_live_artifact_context,
    lessons_for_criteria,
    render_promptfoo_config,
)
from .state import EvaluationFinding, EvaluationPlan, NorthStar, NorthStarAuditState


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_northstar_checkpointer(db_path: str = "outer_loop_northstar_checkpoints.db") -> SqliteSaver:
    """Same rationale as graph.build_checkpointer / backlog_graph.
    build_backlog_checkpointer -- a raw, long-lived connection. A
    separate db file from either of those, since audits are their own
    thread_id namespace and don't need to share storage with runs or
    backlog drafts (though nothing would break if they did).

    Shares graph._apply_sqlite_concurrency_pragmas with the other two
    checkpointer builders -- this file gets hit by the audit scheduler's
    own concurrent tool calls the same way checkpoints.db does by the
    forward-cycle schedulers', so it needs the same WAL/busy_timeout
    treatment, not a separate copy of it."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    graph_mod._apply_sqlite_concurrency_pragmas(conn)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()
    return checkpointer


def _evaluation_runner(config: RunnableConfig):
    configurable = config.get("configurable") or {}
    return configurable.get("evaluation_runner") or run_promptfoo_eval


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------

def prepare_audit_environment(state: dict, config: RunnableConfig) -> dict:
    """Deterministic, runs once, before the human ever sees anything --
    unlike a run's own worktree (which almost always gets bootstrapped as
    a side effect of the inner-loop harness's own dev/test cycle before
    check_precondition ever re-confirms it, see nodes.check_precondition),
    an audit worktree is a bare `git worktree add --detach` off master
    that nothing has ever touched before. Same Makefile contract check as
    a run (install/run/test targets), then actually runs `make install`
    once. A failure here is recorded the same way a malformed evaluator
    output already is -- audits/<id>/error.json, evaluation_findings left
    None -- there's no real verdict to route on, same case the module
    docstring already describes."""
    workspace_path = Path(state["workspace_path"])
    audit_worktree_path = Path(state["audit_worktree_path"])
    audit_id = state["audit_id"]

    ok, reason = git_ops.check_makefile_precondition(audit_worktree_path)
    if ok:
        base_dir = Path((config.get("configurable") or {}).get("base_dir", "."))
        project_env = git_ops.load_project_env(base_dir, state["project_id"])
        ok, reason = git_ops.run_makefile_install(audit_worktree_path, env=project_env)
    from .runtime_guardrails import mode
    if ok and mode() == "strict":
        ok, reason = git_ops.run_makefile_test(audit_worktree_path, env=project_env)
    if ok:
        # Same "run once, deterministically, right after install"
        # treatment as a run's own check_precondition -- see git_ops.
        # generate_repo_digest's docstring for why a failure here fails
        # environment prep outright rather than degrading silently.
        try:
            digest = git_ops.generate_repo_digest(audit_worktree_path)
            git_ops.write_and_commit_outer_loop_files(
                audit_worktree_path,
                {"EVAL_CONTEXT.md": render_eval_context(digest)},
                message="outer-loop: generate EVAL_CONTEXT.md (repo digest)",
            )
        except RuntimeError as exc:
            ok, reason = False, str(exc)

    if not ok:
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{audit_id}/error.json": git_ops.dump_json(
                {"detail": reason, "stage": "prepare_audit_environment"}
            )},
            message=f"outer-loop: north-star audit {audit_id} -- environment setup failed",
        )
        return {"evaluation_findings": None, "environment_ready": False}
    return {"environment_ready": True}


def route_after_prepare_audit_environment(state: dict) -> str:
    return "resolve_plan_reuse" if state.get("environment_ready") else END


def resolve_plan_reuse(state: dict, config: RunnableConfig) -> dict:
    """Decides whether this audit needs await_northstar_plan at all --
    see the module docstring for the full rationale. Reads the prior
    audit's final plan from .outer_loop/northstar_plan_latest.json
    (written by evaluate_northstar whenever it produces a non-empty
    plan). Three outcomes:

    - No prior plan at all -- nothing to reuse, fall through to
      await_northstar_plan with no carried entries.
    - The artifact hasn't actually changed since the prior plan was
      compiled -- the whole plan is still valid, reuse it as-is and skip
      the pause entirely. "Hasn't changed" is deliberately NOT a raw
      commit-sha equality check against state["source_commit"]: that sha
      is workspace_path's master HEAD, and master also carries outer-
      loop's own bookkeeping commits (this very plan, findings,
      observations -- see write_and_commit_outer_loop_files) interleaved
      with actual code merges from promote_run. Two audits run back to
      back with zero runs promoted in between would still see different
      HEAD shas under raw equality, since the first audit's own
      bookkeeping commits already moved HEAD before the second ever
      starts -- see git_ops.code_unchanged_since, which instead diffs
      everything outside OUTER_LOOP_DIR between the two commits.
    - The artifact HAS changed -- only the prior plan's `locked` entries
      (for check_ids that still exist in the current criteria) carry
      forward. If that covers every current criterion, skip the pause
      anyway, re-stamped to the new HEAD; otherwise fall through to
      await_northstar_plan, but with those entries pre-filled in the
      interrupt payload (see await_northstar_plan) so the investigator
      only has to look at what's actually unresolved."""
    workspace_path = Path(state["workspace_path"])
    acceptance_criteria = state["acceptance_criteria"]
    current_ids = {c["id"] for c in acceptance_criteria}

    prior_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/northstar_plan_latest.json")
    prior_plan = json.loads(prior_raw) if prior_raw else None
    if prior_plan is None:
        return {"plan_reuse_carried_entries": [], "plan_reuse_needs_input": True}

    prior_by_id = {c["check_id"]: c for c in prior_plan.get("criteria", []) if c["check_id"] in current_ids}

    prior_source_commit = prior_plan.get("source_commit")
    artifact_unchanged = prior_source_commit is not None and git_ops.code_unchanged_since(
        workspace_path, prior_source_commit, state["source_commit"], exclude_dir=git_ops.OUTER_LOOP_DIR
    )
    if artifact_unchanged:
        reused_plan = {
            "source_commit": state["source_commit"],
            "criteria": [prior_by_id[cid] for cid in current_ids if cid in prior_by_id],
        }
        return {"evaluation_plan": reused_plan, "plan_reuse_needs_input": False}

    carried = [c for c in prior_by_id.values() if c.get("locked")]
    carried_ids = {c["check_id"] for c in carried}
    still_needed = current_ids - carried_ids
    if not still_needed:
        reused_plan = {"source_commit": state["source_commit"], "criteria": carried}
        return {"evaluation_plan": reused_plan, "plan_reuse_needs_input": False}

    return {"plan_reuse_carried_entries": carried, "plan_reuse_needs_input": True}


def route_after_resolve_plan_reuse(state: dict) -> str:
    return "evaluate_northstar" if not state.get("plan_reuse_needs_input", True) else "await_northstar_plan"


def _criteria_needing_cloud_grading(plan: dict) -> list[dict]:
    return [c for c in (plan or {}).get("criteria", []) if c.get("method") == "use-cloud-browser"]


def _evaluate_live_artifact_criteria(
    pairs: list[tuple[dict, dict]],
    audit_worktree_path: Path,
    config: RunnableConfig,
    *,
    task_spec_id: str,
    project_env: dict,
) -> list[dict]:
    """Deliberately duplicated from nodes.py's identical helper rather
    than imported -- small enough to keep this module decoupled from
    nodes.py's internals, same rationale plan_executor._llm_kwargs
    already follows for its own small duplicated helper. See nodes.
    _evaluate_live_artifact_criteria's docstring for the full rationale:
    full per-criterion isolation for method="use-live-artifact", driven
    by outer_loop itself since a single promptfoo eval call is opaque to
    it once started."""
    findings: list[dict] = []
    for criterion, plan_entry in pairs:
        process = git_ops.start_live_artifact(audit_worktree_path, env=project_env)
        ready_ok, ready_detail = git_ops.wait_live_artifact_ready(audit_worktree_path, env=project_env)

        if ready_ok:
            git_ops.write_and_commit_outer_loop_files(
                audit_worktree_path,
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
                audit_worktree_path,
                task_spec_id=task_spec_id,
                objective_summary=f"live-artifact check: {criterion['id']}",
                instruction_template=LIVE_ARTIFACT_INSTRUCTION_TEMPLATE,
                lessons=lessons_for_criteria(config, audit_worktree_path, [criterion]),
            )
            git_ops.write_and_commit_outer_loop_files(
                audit_worktree_path,
                {"promptfoo.config.yaml": config_yaml},
                message=f"outer-loop: render evaluation config (live-artifact: {criterion['id']})",
            )
            findings += _evaluation_runner(config)(audit_worktree_path, env=project_env)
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

        git_ops.stop_live_artifact(audit_worktree_path, process=process, env=project_env)

    return findings


def await_cloud_findings(state: dict, config: RunnableConfig) -> dict:
    """Every path into evaluate_northstar now passes through here first
    (see build_northstar_graph) -- resolve_plan_reuse's fast paths and
    await_northstar_plan's resume both land here before evaluate_
    northstar ever runs. Pauses only when the resolved plan actually has
    method="use-cloud-browser" entries (see state.EvaluationPlanCriterion.
    method's docstring); every audit without one of those sails through
    untouched, same return-{} pass-through shape prepare_audit_
    environment's happy path has.

    This is deliberately NOT skipped by resolve_plan_reuse's "artifact
    unchanged, reuse the whole plan, skip await_northstar_plan" fast
    path -- that fast path reuses the plan's *methodology*, not its
    findings; a locked use-cloud-browser entry is expected to carry
    forward into every future audit (that's the point of locking it),
    and each of those audits still needs the live artifact actually
    graded fresh, not a stale verdict replayed. So this node still pauses
    every single cycle for as long as the plan has any such entry,
    regardless of how resolve_plan_reuse got here.

    No side effects before the interrupt call, on purpose -- same
    reasoning await_northstar_plan's own docstring gives: LangGraph
    re-runs a node's body from the top on resume, so anything before
    interrupt() would otherwise double-fire. Everything that touches
    `external_findings` happens after interrupt() returns, i.e. only
    once, on the resumed pass.

    Resumed via submit_northstar_findings(graph, config, findings),
    which validates completeness (every needed check_id covered, nothing
    extra) before ever calling graph.invoke -- see that function's own
    docstring."""
    plan = state.get("evaluation_plan") or {}
    needs_cloud = _criteria_needing_cloud_grading(plan)
    if not needs_cloud:
        return {}

    criteria_by_id = {c["id"]: c for c in state["acceptance_criteria"]}
    submission = interrupt(
        {
            "stage": "await_cloud_findings",
            "audit_id": state["audit_id"],
            "project_id": state["project_id"],
            "source_commit": state["source_commit"],
            "criteria_needing_cloud_grading": [
                {**criteria_by_id[c["check_id"]], "plan_entry": c}
                for c in needs_cloud
                if c["check_id"] in criteria_by_id
            ],
        }
    )
    findings = list(submission.get("findings", []))
    for f in findings:
        f.setdefault("commit_sha", state["source_commit"])
        crit = criteria_by_id.get(f.get("acceptance_criterion_id"))
        if crit is not None:
            f.setdefault("persona_id", crit["persona_id"])
        f.setdefault("grading_provider", "cloud-session:browser")
    from .runtime_guardrails import mode
    if mode() == "strict":
        from .intelligence.store import FIESStore
        FIESStore(Path((config.get("configurable") or {}).get("base_dir", "."))).record_event(
            "outer_loop.northstar_external_review_completed",
            {"audit_id": state["audit_id"], "source_commit": state["source_commit"],
             "findings": [{"criterion": f.get("acceptance_criterion_id"), "passed": f.get("pass"),
                           "session_id": f.get("session_id"), "evidence_ref": f.get("evidence_ref")} for f in findings]},
            project_id=state["project_id"], run_id=f'{state["project_id"]}/{state["audit_id"]}',
            artifact_id=state["source_commit"],
        )
    return {"external_findings": findings}


def await_northstar_plan(state: dict, config: RunnableConfig) -> dict:
    """Pauses immediately -- reached whenever resolve_plan_reuse decides
    this audit still needs a human-compiled plan (not every audit
    reaches this node anymore -- see resolve_plan_reuse). No
    precondition check first (unlike the per-run graph): there's no
    harness submission to gate here, the artifact being checked is
    whatever master already is. Resumed via
    submit_northstar_plan(graph, config, plan).

    carried_locked_entries in the interrupt payload are locked entries
    resolve_plan_reuse already carried forward from the prior plan --
    shown to the investigator as already-decided, not something they
    need to re-derive. Whatever they submit, those entries are force-
    merged back in afterward so a lock can't be silently overridden for
    the same check_id by a plain resubmission."""
    carried = state.get("plan_reuse_carried_entries") or []
    plan = interrupt(
        {
            "stage": "await_northstar_plan",
            "audit_id": state["audit_id"],
            "source_commit": state["source_commit"],
            "acceptance_criteria": state["acceptance_criteria"],
            "audit_worktree_path": state["audit_worktree_path"],
            "carried_locked_entries": carried,
        }
    )

    carried_by_id = {c["check_id"]: c for c in carried}
    merged_criteria = list(plan.get("criteria", []))
    submitted_ids = {c["check_id"] for c in merged_criteria}
    for cid, c in carried_by_id.items():
        if cid in submitted_ids:
            merged_criteria = [carried_by_id[cid] if x["check_id"] == cid else x for x in merged_criteria]
        else:
            merged_criteria.append(c)
    merged_plan = {"source_commit": plan.get("source_commit", state["source_commit"]), "criteria": merged_criteria}

    workspace_path = Path(state["workspace_path"])
    commit_sha = git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {f"audits/{state['audit_id']}/evaluation_plan.json": git_ops.dump_json(merged_plan)},
        message=f"outer-loop: north-star audit {state['audit_id']} -- record evaluation plan",
    )
    return {"evaluation_plan": merged_plan, "outer_loop_commit_sha": commit_sha}


def evaluate_northstar(state: dict, config: RunnableConfig) -> dict:
    """The same router nodes.evaluate() uses, reused verbatim in shape:
    each criterion resolves via plan_executor.resolve_via_plan if its
    plan entry allows a cheaper answer than a full agentic pass; what's
    left renders into one promptfoo config and runs for real, against
    the disposable audit worktree (never the project's real workspace
    checkout)."""
    workspace_path = Path(state["workspace_path"])
    audit_worktree_path = Path(state["audit_worktree_path"])
    audit_id = state["audit_id"]
    plan = state.get("evaluation_plan") or {}
    acceptance_criteria = state["acceptance_criteria"]
    source_commit = state["source_commit"]
    base_dir = Path((config.get("configurable") or {}).get("base_dir", "."))
    project_env = git_ops.load_project_env(base_dir, state["project_id"])

    plan_by_check_id = {c["check_id"]: c for c in plan.get("criteria", [])}
    from .runtime_guardrails import mode
    if mode() == "strict" and any(
        plan_by_check_id.get(c["id"], {}).get("method") != "use-cloud-browser"
        for c in acceptance_criteria
    ):
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{audit_id}/error.json": git_ops.dump_json({
                "stage": "evaluate_northstar", "detail": "strict mode requires independent external findings for all criteria"
            })},
            message=f"outer-loop: north-star audit {audit_id} requires external reviewer",
        )
        return {"evaluation_findings": None}
    external_findings_by_id = {
        f["acceptance_criterion_id"]: f for f in (state.get("external_findings") or [])
    }
    resolved: list[dict] = []
    remaining_batched: list[dict] = []
    remaining_live_artifact: list[tuple[dict, dict]] = []
    for criterion in acceptance_criteria:
        entry = plan_by_check_id.get(criterion["id"])
        finding = None
        if entry is not None:
            finding = plan_executor.resolve_via_plan(criterion, entry, audit_worktree_path, config)
        # Same fall-through rule as nodes.evaluate(): a missing plan
        # entry, or a narrow check that couldn't produce a trustworthy
        # answer, fall through to the ordinary batched remainder.
        # method="use-live-artifact" gets its own isolated per-criterion
        # cycle below instead -- see _evaluate_live_artifact_criteria.
        # method="use-cloud-browser" was already graded externally and
        # handed back via await_cloud_findings/submit_northstar_findings
        # before this node ever ran -- consume it here rather than
        # re-deriving anything. If it's somehow missing (shouldn't
        # happen: submit_northstar_findings validates completeness
        # before resuming) this falls through to a full agentic pass
        # instead of silently leaving the criterion unchecked.
        if finding is not None:
            resolved.append(finding)
        elif entry is not None and entry.get("method") == "use-live-artifact":
            remaining_live_artifact.append((criterion, entry))
        elif (
            entry is not None
            and entry.get("method") == "use-cloud-browser"
            and criterion["id"] in external_findings_by_id
        ):
            resolved.append(external_findings_by_id[criterion["id"]])
        else:
            remaining_batched.append(criterion)

    raw_findings = list(resolved)
    if remaining_batched:
        config_yaml = render_promptfoo_config(
            remaining_batched,
            audit_worktree_path,
            task_spec_id=audit_id,
            objective_summary=f"north-star audit @ {source_commit[:7]}",
            lessons=lessons_for_criteria(config, audit_worktree_path, remaining_batched),
        )
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{audit_id}/promptfoo.config.yaml": config_yaml},
            message=f"outer-loop: north-star audit {audit_id} -- render evaluation config (plan-routed remainder)",
        )
        # The runner reads <audit-worktree>/.outer_loop/promptfoo.config.yaml
        # (see evaluation_runner.run_promptfoo_eval) -- the commit above is
        # only the audit record in the workspace, so mirror the same bytes
        # as a plain working file into the disposable audit worktree (never
        # committed, never merged; that worktree is thrown away with the audit).
        # A previous crashed run may have left that dir read-only, so go
        # through the same writable-window helper the runner itself uses.
        with git_ops._writable_outer_loop_dir(audit_worktree_path):
            (audit_worktree_path / git_ops.OUTER_LOOP_DIR / "promptfoo.config.yaml").write_text(config_yaml)
        raw_findings += _evaluation_runner(config)(audit_worktree_path, env=project_env)

    if remaining_live_artifact:
        raw_findings += _evaluate_live_artifact_criteria(
            remaining_live_artifact,
            audit_worktree_path,
            config,
            task_spec_id=audit_id,
            project_env=project_env,
        )

    # Self-contained per finding, same discipline as golden.py's
    # GoldenCase.source_commit -- see EvaluationFinding.commit_sha's
    # docstring.
    for f in raw_findings:
        f.setdefault("commit_sha", source_commit)

    try:
        validated = [EvaluationFinding(**f) for f in raw_findings]
    except (ValidationError, TypeError) as exc:
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{audit_id}/error.json": git_ops.dump_json({"detail": str(exc), "raw": raw_findings})},
            message=f"outer-loop: north-star audit {audit_id} -- invalid evaluation output",
        )
        return {"evaluation_findings": None}

    findings = [f.model_dump(by_alias=True) for f in validated]
    commit_sha = git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {f"audits/{audit_id}/findings.json": git_ops.dump_json(findings)},
        message=f"outer-loop: north-star audit {audit_id} -- record findings",
    )

    # Auto-log (never auto-draft) an Observation for every failing
    # finding -- turning one into a backlog entry stays a deliberate
    # human step through the ordinary `draft elicit` path.
    base_dir = workspace_path.parent.parent
    for f in findings:
        if f["pass"]:
            continue
        outcome_word = "could not be judged (unknown)" if f.get("verdict") == "unknown" else "failed"
        try:
            backlog_graph_mod.log_observation(
                base_dir,
                state["project_id"],
                summary=(
                    f"North-star audit {audit_id}: criterion {f['acceptance_criterion_id']} "
                    f"({f.get('statement', 'unknown requirement')}) {outcome_word} -- {f.get('reason', '')}"
                ),
                evidence={
                    "audit_id": audit_id,
                    "acceptance_criterion_id": f["acceptance_criterion_id"],
                    "source_commit": source_commit,
                    "grading_provider": f.get("grading_provider"),
                },
            )
        except (ValueError, FileNotFoundError):
            # Never let observation-logging block the audit from having
            # already recorded its own findings above.
            pass

    return {"evaluation_findings": findings, "outer_loop_commit_sha": commit_sha}


def build_northstar_graph(checkpointer):
    graph = StateGraph(NorthStarAuditState)
    graph.add_node("prepare_audit_environment", prepare_audit_environment)
    graph.add_node("resolve_plan_reuse", resolve_plan_reuse)
    graph.add_node("await_northstar_plan", await_northstar_plan)
    graph.add_node("await_cloud_findings", await_cloud_findings)
    graph.add_node("evaluate_northstar", evaluate_northstar)
    graph.add_edge(START, "prepare_audit_environment")
    graph.add_conditional_edges(
        "prepare_audit_environment",
        route_after_prepare_audit_environment,
        {"resolve_plan_reuse": "resolve_plan_reuse", END: END},
    )
    # Both branches out of resolve_plan_reuse funnel through
    # await_cloud_findings before ever reaching evaluate_northstar --
    # see that node's own docstring for why it isn't skippable the same
    # way await_northstar_plan is.
    graph.add_conditional_edges(
        "resolve_plan_reuse",
        route_after_resolve_plan_reuse,
        {"await_northstar_plan": "await_northstar_plan", "evaluate_northstar": "await_cloud_findings"},
    )
    graph.add_edge("await_northstar_plan", "await_cloud_findings")
    graph.add_edge("await_cloud_findings", "evaluate_northstar")
    graph.add_edge("evaluate_northstar", END)
    return graph.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------------------
# Entrypoints
# ---------------------------------------------------------------------------

def start_northstar_audit(graph, *, project_id: str, base_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Begins an audit against the project's current master HEAD.

    Raises FileNotFoundError if the project doesn't exist, ValueError if
    north_star.json is missing, still the old plain-string shape, or has
    no acceptance_criteria to check against."""
    base_dir = Path(base_dir)
    rails.require_not_paused(base_dir, "a north-star audit")
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")

    north_star_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/north_star.json")
    if not north_star_raw:
        raise ValueError(f"{project_id} has no north_star.json yet -- draft one first (`outer-loop draft ...`)")
    north_star_value = json.loads(north_star_raw)["north_star"]
    if not isinstance(north_star_value, dict):
        raise ValueError(
            f"{project_id}'s north_star.json is still the old plain-string shape -- "
            "run `outer-loop northstar edit` first to move it onto the structured NorthStar shape"
        )
    try:
        validated_north_star = NorthStar(**north_star_value)
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"{project_id}'s north_star.json does not match the structured NorthStar shape: {exc}") from exc
    if not validated_north_star.acceptance_criteria:
        raise ValueError(
            f"{project_id}'s north star has no acceptance_criteria yet -- nothing for an audit to check against"
        )

    source_commit = git_ops.get_commit_sha(workspace_path)
    audit_id = f"audit-{uuid4().hex[:8]}"
    audit_worktree_path = git_ops.create_audit_worktree(base_dir, project_id, audit_id)

    thread_id = f"{project_id}/northstar-{audit_id}"
    config: dict[str, Any] = {
        "configurable": {"thread_id": thread_id, "base_dir": str(base_dir)},
        "metadata": {"project_id": project_id, "audit_id": audit_id},
        "tags": ["outer-loop", "northstar-audit"],
    }
    initial_state: dict[str, Any] = {
        "project_id": project_id,
        "workspace_path": str(workspace_path),
        "audit_worktree_path": str(audit_worktree_path),
        "audit_id": audit_id,
        "source_commit": source_commit,
        "acceptance_criteria": [c.model_dump() for c in validated_north_star.acceptance_criteria],
    }
    result = graph.invoke(initial_state, config=config)
    return result, config


def submit_northstar_plan(graph, config: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """The human's "the plan is compiled" call -- same fail-fast-and-
    synchronous validation rule as resume_evaluation_plan in graph.py.
    An empty criteria list is valid: it just means every criterion falls
    through to a full agentic pass, same as the per-run router's own
    fallback."""
    try:
        validated = EvaluationPlan(**plan)
    except ValidationError as exc:
        raise ValueError(f"plan does not match EvaluationPlan: {exc}") from exc
    return graph.invoke(Command(resume=validated.model_dump()), config=config)


def submit_northstar_findings(graph, config: dict[str, Any], findings: list[dict[str, Any]]) -> dict[str, Any]:
    """The cloud session's "here's what I found" call -- resumes a
    pending await_cloud_findings with a list of {acceptance_criterion_id,
    pass, reason, score?, grading_provider?} dicts, one per criterion
    that node's own interrupt payload listed under
    criteria_needing_cloud_grading (see northstar_audit_status for how
    to read that payload back if it wasn't kept from northstar_audit_
    start/submit_plan's own return value).

    Validated for completeness synchronously, before this ever calls
    graph.invoke -- same fail-fast-outside-the-node discipline submit_
    northstar_plan already follows for the plan itself: every check_id
    await_cloud_findings is actually waiting on must be present, and
    nothing else may be submitted instead. A partial or mistargeted
    submission raises ValueError cleanly here rather than leaving a
    half-resumed checkpoint behind. persona_id/commit_sha/
    grading_provider are filled in automatically (see await_cloud_
    findings) for any finding that leaves them out -- acceptance_
    criterion_id, pass, and reason are the only fields a caller actually
    has to supply."""
    state = graph.get_state(config).values
    plan = state.get("evaluation_plan") or {}
    needed_ids = {c["check_id"] for c in _criteria_needing_cloud_grading(plan)}
    submitted_ids = {f.get("acceptance_criterion_id") for f in findings}
    missing = needed_ids - submitted_ids
    extra = submitted_ids - needed_ids
    if missing:
        raise ValueError(
            f"missing findings for criterion id(s) still awaiting cloud grading: {sorted(missing)}"
        )
    if extra:
        raise ValueError(
            f"findings submitted for criterion id(s) not awaiting cloud grading: {sorted(extra)} -- "
            "only check_ids listed in the pending interrupt's criteria_needing_cloud_grading are expected "
            "(nothing is currently pending at all if this audit isn't paused at await_cloud_findings)"
        )
    for f in findings:
        missing_fields = {"acceptance_criterion_id", "reason"} - set(f)
        if "pass" not in f and "verdict" not in f:
            missing_fields.add("pass (or verdict)")
        if missing_fields:
            raise ValueError(f"finding {f} is missing required field(s): {sorted(missing_fields)}")
        if f.get("verdict") not in (None, "pass", "fail", "unknown"):
            raise ValueError(f"finding {f.get('acceptance_criterion_id')!r}: verdict must be pass|fail|unknown, got {f['verdict']!r}")
        # Gate 1: a verdict-only finding ("unknown" especially) needs no
        # separate `pass`; EvaluationFinding reconciles the two later.
        f.setdefault("pass", f.get("verdict") == "pass")
        from .runtime_guardrails import mode
        if mode() == "strict":
            # Attestations only (shared MCP token): still reject anonymous/unevidenced or non-boolean verdicts.
            bad = [k for k in ("evidence_ref", "session_id") if not isinstance(f.get(k), str) or not f[k].strip()]
            if type(f["pass"]) is not bool:
                bad.append("boolean pass")
            if bad:
                raise ValueError(f"strict finding {f.get('acceptance_criterion_id')!r}: missing/invalid {bad}")
    return graph.invoke(Command(resume={"findings": findings}), config=config)


def is_paused(result: dict[str, Any]) -> bool:
    return bool(result.get("__interrupt__"))


def pending_interrupt(result: dict[str, Any]) -> Optional[dict[str, Any]]:
    interrupts = result.get("__interrupt__") or []
    if not interrupts:
        return None
    return interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
