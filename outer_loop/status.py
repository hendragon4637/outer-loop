"""
Read-only introspection over a run's LangGraph checkpoint: what node is
it sitting at right now, what does that mean in plain terms, and -- if
anything -- what is the one legitimate way to move it forward.

This never mutates state. It exists because the graph itself only has
two ways to answer "where are we": the return value of the last
invoke()/resume_run() call (gone once that call returns and control
passes elsewhere -- a CLI, an API handler, a cron poll), or manually
poking at graph.get_state(config). This module is a stable, documented
wrapper over the latter, since that's the only one still true after a
process restart, a different process, or an operator checking a run
hours later.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import backlog_graph as backlog_graph_mod
from . import calibration as calibration_mod
from . import git_ops
from . import graph as graph_mod

# Every node name the graph can be sitting at, and a short plain-language
# gloss -- kept next to graph.py's node wiring, not auto-derived from it,
# because the wording here is for a human reading a status line, not for
# the graph itself.
_NODE_DESCRIPTIONS: dict[str, str] = {
    "prepare_run": "deterministic -- turning the selected backlog entry into this run's task_spec v1",
    "await_inner_loop": "paused -- waiting for the harness to work the task spec and for the operator to submit it",
    "check_precondition": "checking the Makefile/AGENTS.md contract and .outer_loop/ integrity",
    "await_evaluation_plan": "paused (on by default as of v3; --disable-evaluation-plan opts out) -- waiting for a harness/human to investigate the artifact and submit an evaluation plan",
    "await_external_review": "paused in strict mode -- waiting for a separate approved-client reviewer to submit frozen-criterion findings",
    "evaluate": "running evaluation against the artifact -- agent-rubric per criterion, or routed via a compiled plan if one exists",
    "translate_spec_delta": "turning a failure into the next task-spec version",
    "promote": "merging the run branch into master",
    "escalate": "recording an escalation for a human",
}

_SUBMISSION_SHAPE = {
    "harness_used": "str -- e.g. 'claude-code', 'demo-harness'",
    "commit_sha": "str -- HEAD of the worktree after the harness's own commit(s)",
    "inner_loop_gate_status": "'passed' | 'failed'",
    "submitted_at": "str -- ISO 8601",
    "builder_session_id": "required in strict mode -- distinct approved-client session",
    "workflow_receipt": "required in strict mode -- one primary workflow, actual skill invocation or approved fallback, verified preflight and client references",
}

# Backlog-drafting graph (backlog_graph.py) node descriptions/shapes --
# a structurally different graph/state than the per-run one above, so
# get_backlog_status()/describe_backlog_status() below are their own pair
# of functions rather than branches bolted onto get_status().
_BACKLOG_NODE_DESCRIPTIONS: dict[str, str] = {
    "await_north_star": "paused -- waiting for a human to supply this project's north star (once, ever)",
    "await_elicitation": "paused -- waiting for a human to review/extend the persona pool and draft a task spec",
}

_NORTH_STAR_SHAPE = {"north_star": "str"}

_EVALUATION_PLAN_SHAPE = {
    "source_commit": "str -- the commit investigated to produce this plan",
    "criteria": "[{check_id, location, method: 'read-code'|'run-script'|'use-live-artifact'|'read-output-file'|'use-cloud-browser', verification_notes, script?}]",
}

_CLOUD_FINDINGS_SHAPE = {
    "findings": "[{acceptance_criterion_id, pass: bool, reason: str, score?: float, grading_provider?: str}] "
                 "-- one entry per criterion id listed in the pending interrupt's "
                 "criteria_needing_cloud_grading, no more and no fewer; persona_id/commit_sha/"
                 "grading_provider are filled in automatically if omitted",
}

_ELICITATION_DRAFT_SHAPE = {
    "new_personas": "list of {id, name, role, disposition} -- optional, [] to reuse the pool as-is",
    "task_spec_draft": "{objective_summary, acceptance_criteria: [{id, persona_id, statement, classification}], confidence} -- at least one criterion must be 'structural'",
}


def get_status(graph, config: dict[str, Any]) -> dict[str, Any]:
    """One call, one answer: where this run is, and what -- if
    anything -- needs to happen to move it forward.

    Safe to call at any time, including on a run nobody has touched in
    days, from a process that never saw it start (a checkpointer built
    from the same db_path + the same thread_id in `config` is all this
    needs).
    """
    snapshot = graph.get_state(config)
    values = snapshot.values
    pending = snapshot.next  # () once the run has ended, else the node(s) about to execute

    status: dict[str, Any] = {
        "project_id": values.get("project_id"),
        "run_number": values.get("run_number"),
        "run_branch": values.get("run_branch"),
        "worktree_path": values.get("worktree_path"),
        "task_spec_version": (values.get("task_spec") or {}).get("version"),
    }

    if not pending:
        outcome = values.get("outcome")
        status.update(
            {
                "phase": "finished",
                "current_node": None,
                "description": None,
                "outcome": outcome,
                "escalation": values.get("escalation") if outcome == "escalated" else None,
                "next_action": None,
            }
        )
        return status

    current_node = pending[0]
    status["current_node"] = current_node
    status["description"] = _NODE_DESCRIPTIONS.get(current_node, current_node)

    if current_node == "await_inner_loop":
        status["phase"] = "awaiting_harness"
        status["outcome"] = None
        status["escalation"] = None
        status["next_action"] = {
            "how": "outer_loop.resume_run(graph, config, submission)",
            "submission_shape": _SUBMISSION_SHAPE,
        }
        return status

    if current_node == "await_evaluation_plan":
        status["phase"] = "awaiting_evaluation_plan"
        status["outcome"] = None
        status["escalation"] = None
        status["next_action"] = {
            "how": "outer_loop.resume_evaluation_plan(graph, config, plan)",
            "plan_shape": _EVALUATION_PLAN_SHAPE,
        }
        return status

    if current_node == "await_external_review":
        submitted = values.get("submission") or {}
        status["phase"] = "awaiting_external_review"
        status["outcome"] = None
        status["escalation"] = None
        status["next_action"] = {
            "how": "run_submit_external_review(project_id, run_number, receipt)",
            "artifact_commit_sha": submitted.get("commit_sha"),
            "acceptance_criteria": (values.get("task_spec") or {}).get("acceptance_criteria"),
            "requirements": "independent reviewer session, matching artifact SHA and per-criterion evidence",
        }
        return status

    # Every other node in this graph auto-advances on its own the moment
    # a resume_run()/resume_evaluation_plan() call completes -- there are
    # exactly two manual trigger points in the whole architecture
    # (await_inner_loop, always; await_evaluation_plan, only when a run
    # was started with enable_evaluation_plan=True). Seeing anything else
    # pending here means a graph.invoke(...) call returned mid-graph,
    # which this graph's shape doesn't otherwise produce; it's surfaced
    # rather than hidden so it's obvious if that assumption ever stops
    # holding (e.g. a future node adds its own interrupt()).
    status["phase"] = "advancing"
    status["outcome"] = None
    status["escalation"] = None
    status["next_action"] = {
        "how": "no manual action -- this should resolve on its own during the run's next invoke()",
    }
    return status


def describe_status(status: dict[str, Any]) -> str:
    """One human-readable line, for a CLI, a log line, or a status
    dashboard -- built from get_status()'s output, not the graph
    directly."""
    run = f"{status['project_id']}/run-{status['run_number']}"
    version = status.get("task_spec_version")
    version_note = f" (task_spec v{version})" if version is not None else ""

    if status["phase"] == "finished":
        if status["outcome"] == "promoted":
            return f"{run}: promoted{version_note}"
        reason = (status.get("escalation") or {}).get("trigger_reason", "unknown")
        return f"{run}: escalated ({reason}) -- needs a human"

    if status["phase"] == "awaiting_harness":
        return (
            f"{run}: paused at await_inner_loop{version_note} -- "
            f"waiting on the harness at {status['worktree_path']}, "
            f"then resume_run(graph, config, submission)"
        )

    if status["phase"] == "awaiting_evaluation_plan":
        return (
            f"{run}: paused at await_evaluation_plan{version_note} -- "
            f"waiting on a compiled plan for {status['worktree_path']}, "
            f"then resume_evaluation_plan(graph, config, plan)"
        )

    return f"{run}: at {status['current_node']}{version_note} -- {status['description']}"


# ---------------------------------------------------------------------------
# Backlog-drafting graph status -- same read-only-introspection idea,
# applied to a structurally different graph (backlog_graph.py), so it
# gets its own pair of functions rather than branches on the above.
# ---------------------------------------------------------------------------

def get_backlog_status(graph, config: dict[str, Any]) -> dict[str, Any]:
    """Where a backlog-drafting session is right now, and -- if
    anything -- the one legitimate way to move it forward. Safe to call
    any time, same as get_status()."""
    snapshot = graph.get_state(config)
    values = snapshot.values
    pending = snapshot.next

    status: dict[str, Any] = {"project_id": values.get("project_id")}

    if not pending:
        status.update(
            {
                "phase": "finished",
                "current_node": None,
                "description": None,
                "backlog_entry": values.get("backlog_entry"),
                "next_action": None,
            }
        )
        return status

    current_node = pending[0]
    status["current_node"] = current_node
    status["description"] = _BACKLOG_NODE_DESCRIPTIONS.get(current_node, current_node)

    if current_node == "await_north_star":
        status["phase"] = "awaiting_north_star"
        status["next_action"] = {
            "how": "outer_loop.backlog_graph.supply_north_star(graph, config, north_star=...)",
            "supply_shape": _NORTH_STAR_SHAPE,
        }
        return status

    if current_node == "await_elicitation":
        status["phase"] = "awaiting_elicitation"
        status["next_action"] = {
            "how": "outer_loop.backlog_graph.supply_elicitation(graph, config, new_personas=[...], task_spec_draft={...})",
            "supply_shape": _ELICITATION_DRAFT_SHAPE,
        }
        return status

    # This graph has exactly two interrupts, both handled above; anything
    # else pending is surfaced rather than hidden, same rationale as
    # get_status()'s "advancing" fallback.
    status["phase"] = "advancing"
    status["next_action"] = {"how": "no manual action -- this should resolve on its own"}
    return status


def describe_backlog_status(status: dict[str, Any]) -> str:
    """One human-readable line, built from get_backlog_status()'s
    output."""
    project = status["project_id"]

    if status["phase"] == "finished":
        entry = status.get("backlog_entry") or {}
        return f"{project}: backlog entry {entry.get('task_spec_id', '?')} drafted and ready to run"

    if status["phase"] == "awaiting_north_star":
        return (
            f"{project}: paused at await_north_star -- "
            f"then backlog_graph.supply_north_star(graph, config, north_star=...)"
        )

    if status["phase"] == "awaiting_elicitation":
        return (
            f"{project}: paused at await_elicitation -- "
            f"then backlog_graph.supply_elicitation(graph, config, new_personas=[...], task_spec_draft={{...}})"
        )

    return f"{project}: at {status['current_node']} -- {status['description']}"
# ---------------------------------------------------------------------------
# North-star audit graph status (northstar_graph.py) -- same read-only-
# introspection idea, applied to the third, project-scoped graph. Reuses
# _EVALUATION_PLAN_SHAPE above since northstar_graph's plan stage is the
# same EvaluationPlan model, just submitted through a different function.
# ---------------------------------------------------------------------------

_NORTHSTAR_AUDIT_NODE_DESCRIPTIONS: dict[str, str] = {
    "prepare_audit_environment": "setting up the disposable audit worktree -- checking the Makefile contract and running `make install` once",
    "resolve_plan_reuse": "checking whether the prior audit's evaluation plan (or its locked entries) can be reused instead of pausing for a fresh one",
    "await_northstar_plan": "paused -- waiting for a human to compile and submit an evaluation plan for this audit",
    "await_cloud_findings": "paused -- waiting for an external grader (a cloud session, over the live artifact) to submit findings for this plan's use-cloud-browser criteria",
    "evaluate_northstar": "running evaluation against the disposable audit worktree -- agent-rubric per criterion, or routed via the submitted plan",
}


def get_northstar_audit_status(graph, config: dict[str, Any]) -> dict[str, Any]:
    """Where a north-star audit is right now, and -- if anything -- the
    one legitimate way to move it forward. Safe to call any time, same
    as get_status()/get_backlog_status()."""
    snapshot = graph.get_state(config)
    values = snapshot.values
    pending = snapshot.next

    status: dict[str, Any] = {
        "project_id": values.get("project_id"),
        "audit_id": values.get("audit_id"),
        "source_commit": values.get("source_commit"),
    }

    if not pending:
        findings = values.get("evaluation_findings")
        if findings is None:
            outcome = "errored"
        elif all(f["pass"] for f in findings):
            outcome = "all_passed"
        else:
            outcome = "has_failures"
        status.update(
            {
                "phase": "finished",
                "current_node": None,
                "description": None,
                "outcome": outcome,
                "evaluation_findings": findings,
                "next_action": None,
            }
        )
        return status

    current_node = pending[0]
    status["current_node"] = current_node
    status["description"] = _NORTHSTAR_AUDIT_NODE_DESCRIPTIONS.get(current_node, current_node)

    if current_node == "await_northstar_plan":
        status["phase"] = "awaiting_evaluation_plan"
        status["outcome"] = None
        status["next_action"] = {
            "how": "outer_loop.northstar_graph.submit_northstar_plan(graph, config, plan)",
            "plan_shape": _EVALUATION_PLAN_SHAPE,
        }
        return status

    if current_node == "await_cloud_findings":
        status["phase"] = "awaiting_cloud_findings"
        status["outcome"] = None
        status["next_action"] = {
            "how": "outer_loop.northstar_graph.submit_northstar_findings(graph, config, findings)",
            "findings_shape": _CLOUD_FINDINGS_SHAPE,
            "criteria_needing_cloud_grading": "see the pending interrupt payload this status call's own "
                                                "__interrupt__ carries, or re-read it via graph.get_state("
                                                "config).tasks -- listed there as criteria_needing_cloud_grading",
        }
        return status

    status["phase"] = "advancing"
    status["outcome"] = None
    status["next_action"] = {
        "how": "no manual action -- this should resolve on its own during the audit's next invoke()",
    }
    return status


def describe_northstar_audit_status(status: dict[str, Any]) -> str:
    """One human-readable line, built from get_northstar_audit_status()'s
    output."""
    label = f"{status['project_id']}/{status['audit_id']}"

    if status["phase"] == "finished":
        outcome = status["outcome"]
        if outcome == "all_passed":
            return f"{label}: finished -- all criteria passed"
        if outcome == "errored":
            return (
                f"{label}: finished -- no real findings were produced (environment setup or evaluator "
                f"output failed), see audits/{status['audit_id']}/error.json for detail"
            )
        failed = [f["acceptance_criterion_id"] for f in (status.get("evaluation_findings") or []) if not f["pass"]]
        return f"{label}: finished -- {len(failed)} criterion(s) failed ({', '.join(failed)}), observations auto-logged"

    if status["phase"] == "awaiting_evaluation_plan":
        return (
            f"{label}: paused at await_northstar_plan -- "
            f"then northstar_graph.submit_northstar_plan(graph, config, plan)"
        )

    if status["phase"] == "awaiting_cloud_findings":
        return (
            f"{label}: paused at await_cloud_findings -- waiting on an external grader's findings for "
            f"this plan's use-cloud-browser criteria, then northstar_graph.submit_northstar_findings"
            f"(graph, config, findings)"
        )

    return f"{label}: at {status['current_node']} -- {status['description']}"


def get_backlog_kanban(base_dir: Path, project_id: str) -> dict[str, Any]:
    """Every backlog entry for a project, bucketed into one of four
    columns -- "todo" (no run has ever been started against it yet),
    "in_progress" (its most recent run hasn't finished), "done" (most
    recent run promoted), "failed" (most recent run escalated). An entry
    with more than one run against it (a second attempt after an earlier
    one escalated, e.g.) is bucketed by its highest run_number only --
    "runs" on the returned entry lists all of them, oldest first, so
    nothing about earlier attempts is lost, just not what decides the
    column.

    Safe to call at any time, from any process -- same "just reads
    committed files plus checkpointer state" contract as get_status."""
    base_dir = Path(base_dir)
    entries = backlog_graph_mod.list_backlog(base_dir, project_id)

    runs_by_backlog_id: dict[str, list[dict[str, Any]]] = {}
    worktrees_root = base_dir / "worktrees" / project_id
    if worktrees_root.exists():
        run_dirs = sorted(
            (p for p in worktrees_root.iterdir() if p.is_dir() and p.name.startswith("run-")),
            key=lambda p: p.name,
        )
        graph = None
        for run_dir in run_dirs:
            try:
                run_number = int(run_dir.name.split("run-", 1)[1])
            except ValueError:
                continue
            run_meta_raw = git_ops.read_worktree_file(run_dir, f"{git_ops.OUTER_LOOP_DIR}/run_meta.json")
            if not run_meta_raw:
                continue  # worktree exists but never got past prepare_run's own commit
            run_meta = json.loads(run_meta_raw)
            backlog_id = run_meta.get("backlog_id")
            if not backlog_id:
                continue

            if graph is None:
                graph = graph_mod.build_graph(graph_mod.build_checkpointer(str(base_dir / "checkpoints.db")))
            config = {"configurable": {"thread_id": f"{project_id}/run-{run_number}", "base_dir": str(base_dir)}}
            snapshot = graph.get_state(config)
            if snapshot.next:
                run_status = "in_progress"
            else:
                outcome = snapshot.values.get("outcome")
                run_status = "done" if outcome == "promoted" else "failed" if outcome == "escalated" else "in_progress"

            runs_by_backlog_id.setdefault(backlog_id, []).append(
                {"run_number": run_number, "status": run_status, "started_at": run_meta.get("started_at")}
            )

    columns: dict[str, list[dict[str, Any]]] = {"todo": [], "in_progress": [], "done": [], "failed": []}
    for entry in entries:
        task_spec_id = entry["task_spec_id"]
        runs = sorted(runs_by_backlog_id.get(task_spec_id, []), key=lambda r: r["run_number"])
        latest = runs[-1] if runs else None
        column = latest["status"] if latest else "todo"
        columns[column].append(
            {
                "task_spec_id": task_spec_id,
                "objective_summary": entry["objective_summary"],
                "confidence": entry["confidence"],
                "created_at": entry.get("created_at"),
                "runs": runs,
                "latest_run_number": latest["run_number"] if latest else None,
            }
        )

    return {"project_id": project_id, "columns": columns}


def describe_backlog_kanban(kanban: dict[str, Any]) -> str:
    """One human-readable multi-line block, for a CLI -- built from
    get_backlog_kanban()'s output."""
    lines = [f"{kanban['project_id']}: backlog kanban"]
    for column in ("todo", "in_progress", "done", "failed"):
        cards = kanban["columns"][column]
        lines.append(f"  {column} ({len(cards)})")
        for card in cards:
            run_note = f" [run-{card['latest_run_number']}]" if card["latest_run_number"] is not None else ""
            lines.append(f"    {card['task_spec_id']:44}{run_note}  {card['objective_summary']}")
    return "\n".join(lines)


def get_project_score(base_dir: Path, project_id: str) -> dict[str, Any]:
    """A project's two independent trust signals, side by side -- never
    fused into one number, because they're not the same unit of
    measurement. "audit_score" is project/master-scoped: the most
    recently *finished* north-star audit's pass rate (passed criteria
    over total), derived the same way the control-plane's Golden tab
    already reduces a golden case's own evaluation_result. "calibration
    _cycles" is run+persona-scoped: every calibration cycle on file
    (calibration.list_cycles), each with its own agreement_score and
    kappa for one persona's real observations against one run's judge
    findings -- see calibration.py's own docstring for why that scope is
    real and not an oversight. Reconciling the two into a single verdict
    (good / not-yet-reviewed / needs-calibration / has-failures) is left
    to the caller -- the control-plane UI, today -- since the threshold
    policy for "good" is a display decision, not a fact this module can
    derive on its own.

    Safe to call at any time, from any process -- reads only committed
    files (audits/*/findings.json, calibration/*.json), no checkpointer
    or graph.get_state() involved, same "just reads what's on disk"
    contract as get_backlog_kanban."""
    base_dir = Path(base_dir)

    # Built on list_audits_for_project rather than its own directory scan
    # (that used to be the only place this scan lived) -- the latest
    # *finished* audit, by real commit time (as_of), same "audit_id
    # itself carries no chronological meaning" reasoning that function's
    # own docstring states.
    audit_score: dict[str, Any] | None = None
    finished = [a for a in list_audits_for_project(base_dir, project_id) if a["status"] == "finished"]
    if finished:
        latest = max(finished, key=lambda a: a["as_of"])
        audit_score = {
            "audit_id": latest["audit_id"],
            "passed": latest["passed"],
            "total": latest["total"],
            "score": latest["score"],
            "as_of": latest["as_of"],
        }

    return {
        "project_id": project_id,
        "audit_score": audit_score,
        "calibration_cycles": calibration_mod.list_cycles(base_dir, project_id),
    }


def describe_project_score(score: dict[str, Any]) -> str:
    """One human-readable multi-line block, for a CLI -- built from
    get_project_score()'s output."""
    lines = [f"{score['project_id']}: trust signals"]
    a = score["audit_score"]
    if a is None:
        lines.append("  audit score: no finished audit yet")
    else:
        pct = f"{a['score'] * 100:.0f}%" if a["score"] is not None else "n/a"
        lines.append(f"  audit score: {a['passed']}/{a['total']} passed ({pct}) -- {a['audit_id']}, as of {a['as_of']}")
    cycles = score["calibration_cycles"]
    if not cycles:
        lines.append("  calibration: no cycles run yet -- audit score above isn't corroborated by any persona review")
    else:
        lines.append(f"  calibration: {len(cycles)} cycle(s) on file, newest first")
        for c in cycles:
            kappa = f"{c['kappa']:.2f}" if c.get("kappa") is not None else "n/a"
            agreement = f"{c['agreement_score']:.2f}" if c.get("agreement_score") is not None else "n/a"
            lines.append(
                f"    {c['run_id']} / {c['persona_id']}: agreement={agreement} kappa={kappa} "
                f"status={c.get('status')} ({c['ran_at']})"
            )
    return "\n".join(lines)


def list_projects(base_dir: Path) -> list[str]:
    """Every project (workspace/<project_id>/) under base_dir, sorted --
    the same scan mcp_server.py's own list_projects tool already did
    inline; pulled out here so get_operator_score below (and any other
    caller that needs to walk every project) doesn't duplicate it a
    second time."""
    root = Path(base_dir) / "workspace"
    if not root.exists():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


def list_audits_for_project(base_dir: Path, project_id: str) -> list[dict[str, Any]]:
    """Every north-star audit this project has *any* committed trace of,
    newest first -- the real primitive get_project_score's own audit_score
    used to compute inline via its own one-off directory scan (picking
    only the single latest finished one). That scan is now built on top
    of this function instead of duplicating it, so "the latest one" and
    "all of them" can never quietly drift apart.

    This was, until now, a real gap: nothing in outer_loop itself could
    answer "list every audit for a project" -- only the control-plane's
    own local index (its `discover_audit_ids`, referenced in this
    module's other comments) worked around it, via its own directory
    scan with its own, different enumeration gaps. This function is the
    same underlying scan, done once, correctly, here.

    Each entry: {"audit_id", "status", "passed", "total", "score",
    "as_of"}. `status` is "finished" (findings.json committed -- passed/
    total/score are real numbers), "escalated" (error.json committed
    instead -- an audit that reached evaluate_northstar but didn't
    produce real findings; passed/total/score are None), or
    "in_progress" (evaluation_plan.json and/or promptfoo.config.yaml
    committed, but neither findings.json nor error.json yet -- audit_
    score's own comment already noted this case has no score, just
    excluded it entirely; here it's surfaced honestly instead of
    dropped). `as_of` is the mtime of whichever file in that audit's own
    directory was written most recently -- a real, monotonic-enough
    proxy for "when did this audit last make progress", since audit_id
    itself (`audit-{uuid4().hex[:8]}`) carries no chronological meaning
    (see get_project_score's own comment on why sorting by the id string
    would be wrong).

    One real, stated limitation, not silently papered over: an audit
    that hasn't committed a single file yet -- freshly started, still
    sitting at await_northstar_plan with nothing submitted -- has no
    on-disk trace under .outer_loop/audits/ at all, so it's invisible to
    a directory scan and doesn't appear here. Its state still exists, in
    the northstar checkpointer, reachable via
    get_northstar_audit_status(...) if you already know its audit_id;
    there's no discovery path to that audit_id from nothing but a
    project_id until it commits its first file. Not solved here --
    stated, the same way this codebase states every other real scoping
    boundary rather than guessing past it."""
    base_dir = Path(base_dir)
    audits_dir = base_dir / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / "audits"
    if not audits_dir.exists():
        return []

    entries: list[dict[str, Any]] = []
    for d in sorted(audits_dir.iterdir()):
        if not d.is_dir():
            continue
        files = [f for f in d.iterdir() if f.is_file()]
        if not files:
            continue
        as_of_mtime = max(f.stat().st_mtime for f in files)
        findings_path = d / "findings.json"
        error_path = d / "error.json"
        if findings_path.exists():
            findings = json.loads(findings_path.read_text())
            total = len(findings)
            passed = sum(1 for f in findings if f.get("pass"))
            entries.append({
                "audit_id": d.name,
                "status": "finished",
                "passed": passed,
                "total": total,
                # Gate 1: findings the judge could not call (verdict "unknown")
                # count against `score` (they are not passes) but are reported
                # separately so a low score is not mistaken for failing criteria.
                "unknown": sum(1 for f in findings if f.get("verdict") == "unknown"),
                "score": (passed / total) if total else None,
                "as_of": datetime.fromtimestamp(as_of_mtime, tz=timezone.utc).isoformat(),
            })
        elif error_path.exists():
            entries.append({
                "audit_id": d.name,
                "status": "escalated",
                "passed": None,
                "total": None,
                "score": None,
                "as_of": datetime.fromtimestamp(as_of_mtime, tz=timezone.utc).isoformat(),
            })
        else:
            entries.append({
                "audit_id": d.name,
                "status": "in_progress",
                "passed": None,
                "total": None,
                "score": None,
                "as_of": datetime.fromtimestamp(as_of_mtime, tz=timezone.utc).isoformat(),
            })

    return sorted(entries, key=lambda e: e["as_of"], reverse=True)


def get_operator_score(base_dir: Path) -> dict[str, Any]:
    """The cross-project counterpart to get_project_score's own audit_
    score/calibration_cycles: "how calibrated am I with you, overall" --
    spanning every project instead of one. Built directly on
    review-based calibration (calibration.split_reviews_by_reviewer_kind
    / tally_reviews -- see that module's own docstring for why this is
    the FindingReview mechanism, not run_cycle_for_run's real-observation
    one): every scope="audit" review across every project, combined and
    re-split into "overall"/"auto"/"human" buckets fresh on every call --
    never a sum of previously-written review_calibration/*.json records,
    which could be stale (a project's own records only update when
    someone remembers to call calibration_from_reviews again for that
    specific audit) or simply not exist yet for an audit nobody has run
    that command against. Reading straight from every review on file,
    every time, is the same "just reads what's on disk, safe to call any
    time" contract get_project_score/get_backlog_kanban already follow --
    this is a live rollup, not a cache.

    "projects" breaks the same combined split down per project, so a
    divergence isn't hidden inside one grand total -- one project with
    consistently low auto/human agreement shouldn't get averaged away by
    several others with high agreement. Same "side by side, never fused"
    principle get_project_score already applies to audit_score vs.
    calibration_cycles, one level up.

    A project with no projects at all on file returns the same
    all-zero/None shape tally_reviews([]) already returns for an empty
    batch -- not an error, not a fabricated number."""
    from . import calibration as calibration_mod  # local import: avoids a module-level cycle (calibration.py doesn't import status.py, but keeping this import local mirrors how this file's other cross-module reads stay scoped to the function that needs them)
    from . import review as review_mod

    base_dir = Path(base_dir)
    projects: list[dict[str, Any]] = []
    all_reviews: list[dict[str, Any]] = []
    for project_id in list_projects(base_dir):
        workspace_path = base_dir / "workspace" / project_id
        project_reviews = [r for r in review_mod.list_reviews(workspace_path) if r["scope"] == "audit"]
        all_reviews.extend(project_reviews)
        projects.append({
            "project_id": project_id,
            **calibration_mod.split_reviews_by_reviewer_kind(project_reviews),
        })

    return {
        **calibration_mod.split_reviews_by_reviewer_kind(all_reviews),
        "projects": projects,
    }


def describe_operator_score(score: dict[str, Any]) -> str:
    """One human-readable multi-line block, for a CLI -- built from
    get_operator_score()'s output."""
    def _bucket_str(label: str, bucket: dict[str, Any]) -> str:
        agreement = f"{bucket['agreement_score']:.2f}" if bucket.get("agreement_score") is not None else "n/a"
        kappa = f"{bucket['kappa']:.2f}" if bucket.get("kappa") is not None else "n/a"
        return f"  {label:8} n={bucket['count']:<4} agreement={agreement} kappa={kappa}"

    lines = ["operator score: cross-project auto/human review agreement"]
    lines.append(_bucket_str("overall", score["overall"]))
    lines.append(_bucket_str("auto", score["auto"]))
    lines.append(_bucket_str("human", score["human"]))
    if not score["projects"]:
        lines.append("  (no projects on file)")
    else:
        lines.append("  by project:")
        for p in score["projects"]:
            if p["overall"]["count"] == 0:
                lines.append(f"    {p['project_id']}: no audit reviews yet")
                continue
            auto_a = f"{p['auto']['agreement_score']:.2f}" if p["auto"]["agreement_score"] is not None else "n/a"
            human_a = f"{p['human']['agreement_score']:.2f}" if p["human"]["agreement_score"] is not None else "n/a"
            lines.append(f"    {p['project_id']}: auto={auto_a} (n={p['auto']['count']})  human={human_a} (n={p['human']['count']})")
    return "\n".join(lines)
