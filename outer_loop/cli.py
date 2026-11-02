"""
Thin CLI launcher. No logic lives here that doesn't already live in
graph.py / backlog_graph.py / status.py -- every command is a direct call
into those, plus JSON in/out and a handful of ergonomic defaults (auto
run-number, auto commit_sha/submitted_at) that would otherwise be
boilerplate in every caller's own script. There is no second
implementation of anything.

    outer-loop init PROJECT_ID
    outer-loop draft start / north-star / elicit / status
    outer-loop backlog list
    outer-loop observation log / list
    outer-loop run start / resume / submit-evaluation-plan / status
    (submit-evaluation-plan on every run unless started with --disable-evaluation-plan)
    outer-loop golden capture / run / capture-from-review-run / capture-from-review-audit
    outer-loop northstar edit / audit-start / audit-submit-plan / audit-status
    outer-loop findings review-run / review-audit / list-reviews-run / list-reviews-audit
    outer-loop policy add / list / retrieve / promote
    outer-loop fies status / event / events / dataset-draft-from-events / dataset-publish / datasets / assess / agreement / experiment / experiments / approve
    outer-loop calibration run / from-reviews / diff

`base_dir` defaults to $OUTER_LOOP_BASE_DIR, or ./outer-loop-home if
that's unset; every command also takes --base-dir to override.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import typer

from . import backlog_graph as backlog_graph_mod
from . import calibration as calibration_mod
from . import benefit_gate as benefit_gate_mod
from . import calibration_diff as calibration_diff_mod
from . import curriculum as curriculum_mod
from . import dream as dream_mod
from . import entropy as entropy_mod
from . import manager_plan as manager_plan_mod
from . import policy_lifecycle as lifecycle_mod
from . import evaluation_runner as evaluation_runner_mod
from . import git_ops
from . import golden as golden_mod
from . import golden_labels as golden_labels_mod
from . import golden_runner as golden_runner_mod
from . import graph as graph_mod
from . import harness_supervisor
from . import judge_metrics as judge_metrics_mod
from . import judge_prompts as judge_prompts_mod
from . import judge_replay as judge_replay_mod
from . import northstar_graph as northstar_graph_mod
from . import data_routing as data_routing_mod
from . import observability as observability_mod
from . import policy as policy_mod
from . import rails as rails_mod
from . import review as review_mod
from . import status as status_mod
from .intelligence import FIESStore
from .intelligence.self_improvement import SelfImprovementManager
from .intelligence.harness_optimization import HarnessOptimizationManager

app = typer.Typer(help="Outer Loop -- backlog drafting + run orchestration", no_args_is_help=True)
draft_app = typer.Typer(help="Backlog-drafting graph: await_north_star / await_elicitation", no_args_is_help=True)
run_app = typer.Typer(help="Per-run graph: prepare_run -> await_inner_loop -> ...", no_args_is_help=True)
backlog_app = typer.Typer(help="Read-only: what's drafted and ready to run", no_args_is_help=True)
observation_app = typer.Typer(help="Real-world signal about a promoted run, for observation-feedback drafting", no_args_is_help=True)
golden_app = typer.Typer(help="Golden-case capture + shadow-mode replay (golden.py / golden_runner.py) -- see outer_loop_golden_set_design.md", no_args_is_help=True)
northstar_app = typer.Typer(help="Structured north star: direct edit, and the project-scoped audit graph (northstar_graph.py)", no_args_is_help=True)
findings_app = typer.Typer(help="Human review (agree/disagree) of a judge's evaluation findings -- run-level or audit-level", no_args_is_help=True)
calibration_app = typer.Typer(help="Real-observations-vs-evaluation-findings calibration cycle (calibration_graph.py) -- agreement_score + kappa, optional persona revision", no_args_is_help=True)
bootstrap_app = typer.Typer(help="Unattended invent-elicit-run-audit cycles, for gathering real experience data to review -- see harness_supervisor.run_bootstrap_cycle", no_args_is_help=True)
policy_app = typer.Typer(help="Evaluation-policy store: golden_example/lesson entries retrieved at audit time, scoped per-criterion (policy.py)", no_args_is_help=True)
app.add_typer(draft_app, name="draft")
app.add_typer(run_app, name="run")
app.add_typer(backlog_app, name="backlog")
app.add_typer(observation_app, name="observation")
app.add_typer(golden_app, name="golden")
app.add_typer(northstar_app, name="northstar")
app.add_typer(findings_app, name="findings")
app.add_typer(calibration_app, name="calibration")
app.add_typer(bootstrap_app, name="bootstrap")
app.add_typer(policy_app, name="policy")
judge_app = typer.Typer(help="Judge measurement (Gate 1): golden labels/splits, replay of the production judge, metrics, versioned judge prompts", no_args_is_help=True)
app.add_typer(judge_app, name="judge")
lessons_app = typer.Typer(help="Lessons (Gate 2): lifecycle, snapshots, benefit gate, dream, curriculum, entropy", no_args_is_help=True)
app.add_typer(lessons_app, name="lessons")
manager_app = typer.Typer(help="Manager (Gate 3): deterministic snapshot, plan-only alert catalogue, recorded fixtures", no_args_is_help=True)
app.add_typer(manager_app, name="manager")
rails_app = typer.Typer(help="Operational rails (rails.py): PAUSE, run locks, circuit breaker, budgets, snapshot/heartbeat", no_args_is_help=True)
app.add_typer(rails_app, name="rails")


def _refusal_hook(exc_type, exc, tb):
    """Uncaught rail / data-routing refusals are expected operational
    outcomes, not crashes: print one line, exit 3 (distinct from error 1)."""
    if issubclass(exc_type, (rails_mod.RailsRefusal, data_routing_mod.DataRoutingRefusal)):
        typer.secho(f"refused: {exc}", fg=typer.colors.YELLOW, err=True)
        raise SystemExit(3)
    sys.__excepthook__(exc_type, exc, tb)


sys.excepthook = _refusal_hook

_BASE_DIR_ENV = "OUTER_LOOP_BASE_DIR"
_DEFAULT_BASE_DIR = "./outer-loop-home"

BaseDirOption = typer.Option(
    None, "--base-dir", envvar=_BASE_DIR_ENV,
    help=f"Defaults to ${_BASE_DIR_ENV} or {_DEFAULT_BASE_DIR}",
)


# ---------------------------------------------------------------------------
# helpers -- not logic, just plumbing shared by the commands below
# ---------------------------------------------------------------------------

def _base_dir(base_dir: Optional[Path]) -> Path:
    return base_dir if base_dir is not None else Path(os.environ.get(_BASE_DIR_ENV, _DEFAULT_BASE_DIR))


def _echo_json(obj) -> None:
    typer.echo(json.dumps(obj, indent=2, default=str))


def _fies_capture(base_dir: Path, event_type: str, payload: dict, **refs) -> None:
    """Best-effort telemetry: observability must never break factory work."""
    try:
        FIESStore(base_dir).record_event(event_type, payload, **refs)
    except Exception as exc:  # telemetry failure is visible but non-fatal
        typer.secho(f"FIES capture warning: {exc}", fg=typer.colors.YELLOW, err=True)


def _fail(exc: Exception) -> "typer.Exit":
    typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
    return typer.Exit(code=1)


def _read_json_payload(inline: Optional[str], file: Optional[Path]) -> dict:
    if inline is not None:
        raw = inline
    elif file is not None:
        raw = file.read_text()
    elif not sys.stdin.isatty():
        raw = sys.stdin.read()
    else:
        raise typer.BadParameter("supply --payload, --file, or pipe JSON on stdin")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise typer.BadParameter(f"not valid JSON: {exc}") from exc


def _read_text_or_json_field(inline: Optional[str], file: Optional[Path], field: str) -> str:
    """Accepts either the raw string, or the {"<field>": "..."} JSON block
    a drafting chat actually outputs -- paste either, verbatim, no need to
    extract the field by hand first."""
    if inline is not None:
        raw = inline
    elif file is not None:
        raw = file.read_text()
    elif not sys.stdin.isatty():
        raw = sys.stdin.read()
    else:
        raise typer.BadParameter("supply --text, --file, or pipe text/JSON on stdin")
    raw = raw.strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    if isinstance(parsed, dict) and field in parsed:
        return parsed[field]
    return raw


def _run_checkpointer(base_dir: Path):
    return graph_mod.build_checkpointer(str(base_dir / "checkpoints.db"))


def _backlog_checkpointer(base_dir: Path):
    return backlog_graph_mod.build_backlog_checkpointer(str(base_dir / "backlog.db"))


def _run_config(project_id: str, run_number: int, base_dir: Path) -> dict:
    # Mirrors graph._base_config's trace attrs: CLI rebuilds config from
    # thread_id alone on resume/submit/status, so re-attach the Langfuse
    # mapping here or those invokes trace unattributed.
    thread_id = f"{project_id}/run-{run_number}"
    handler = graph_mod.build_langfuse_handler()
    callbacks = [handler] if handler else []
    return {
        "configurable": {"thread_id": thread_id, "base_dir": str(base_dir)},
        "callbacks": callbacks,
        "metadata": {
            "project_id": project_id,
            "langfuse_user_id": project_id,
            "langfuse_session_id": thread_id,
        },
        "tags": ["outer-loop", "run"],
    }


def _backlog_config(draft_id: str, base_dir: Path) -> dict:
    return {"configurable": {"thread_id": draft_id, "base_dir": str(base_dir)}}


def _next_run_number(base_dir: Path, project_id: str) -> int:
    root = base_dir / "worktrees" / project_id
    if not root.exists():
        return 1
    nums = []
    for p in root.iterdir():
        if p.is_dir() and p.name.startswith("run-"):
            try:
                nums.append(int(p.name.split("run-", 1)[1]))
            except ValueError:
                continue
    return (max(nums) + 1) if nums else 1


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------

@app.command("init")
def init_cmd(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """One-time: workspace/<project_id>/ (git init -b master, seed commit)."""
    bd = _base_dir(base_dir)
    try:
        graph_mod.init_project(bd, project_id)
    except git_ops.ProjectAlreadyExists as exc:
        raise _fail(exc)
    _fies_capture(bd, "project.initialized", {"project_id": project_id}, project_id=project_id)
    typer.echo(f"initialized {project_id!r} under {bd}")


@app.command("promote-from-github")
def promote_from_github_cmd(project_id: str, branch_name: str, base_dir: Optional[Path] = BaseDirOption):
    """Fetch branch_name from this project's `github` remote (a cloud
session's own inner-loop work, pushed directly to GitHub -- see
github_mirror.py) and merge it into this device's Gitea-tracked master.
The one step that makes a cloud-produced change actually land in Gitea
rather than sitting on GitHub indefinitely -- call it once a cloud-run
branch is actually finished, not on every push to it."""
    bd = _base_dir(base_dir)
    try:
        sha = git_ops.promote_from_github(bd, project_id, branch_name)
    except git_ops.GitHubPromoteError as exc:
        raise _fail(exc)
    typer.echo(f"promoted {project_id}/{branch_name} from github -> master @ {sha}")


@app.command("operator-score")
def operator_score_cmd(base_dir: Optional[Path] = BaseDirOption):
    """Cross-project counterpart to `northstar project-score`: how
    calibrated auto/human review agreement is overall, and broken down
    per project -- built live from every scope="audit" FindingReview on
    file (never a cache), so it's always current with whatever's been
    reviewed. See status.get_operator_score for the full reasoning."""
    bd = _base_dir(base_dir)
    score = status_mod.get_operator_score(bd)
    typer.echo(status_mod.describe_operator_score(score))
    _echo_json(score)


# ---------------------------------------------------------------------------
# draft (backlog_graph.py)
# ---------------------------------------------------------------------------

@draft_app.command("start")
def draft_start(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Begin a backlog-drafting session. Pauses at await_north_star (a
    project's first-ever draft) or await_elicitation (north star already
    on file). Prints 'draft_id' -- every other `draft` command needs it,
    and it has no other way to be recovered, so save it."""
    bd = _base_dir(base_dir)
    try:
        bg = backlog_graph_mod.build_backlog_graph(_backlog_checkpointer(bd))
        result, config = backlog_graph_mod.start_backlog_draft(bg, project_id=project_id, base_dir=bd)
    except FileNotFoundError as exc:
        raise _fail(exc)
    _echo_json({
        "draft_id": config["configurable"]["thread_id"],
        "pending": backlog_graph_mod.pending_request(result),
    })


@draft_app.command("north-star")
def draft_north_star(
    draft_id: str,
    text: Optional[str] = typer.Option(None, "--text", help='The north star itself, or the chat\'s {"north_star": "..."} block'),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, help="Read from a file instead of --text/stdin"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Supply the project's north star -- created once, never updated."""
    bd = _base_dir(base_dir)
    north_star = _read_text_or_json_field(text, file, "north_star")
    bg = backlog_graph_mod.build_backlog_graph(_backlog_checkpointer(bd))
    config = _backlog_config(draft_id, bd)
    try:
        result = backlog_graph_mod.supply_north_star(bg, config, north_star=north_star)
    except ValueError as exc:
        raise _fail(exc)
    _echo_json({"draft_id": draft_id, "pending": backlog_graph_mod.pending_request(result)})


@draft_app.command("elicit")
def draft_elicit(
    draft_id: str,
    payload: Optional[str] = typer.Option(None, "--payload", help='The chat\'s full {"new_personas": [...], "task_spec_draft": {...}} block'),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, help="Read from a file instead of --payload/stdin"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Supply persona additions + a task-spec draft. Produces one new,
    immutable backlog entry."""
    bd = _base_dir(base_dir)
    body = _read_json_payload(payload, file)
    if "task_spec_draft" not in body:
        raise typer.BadParameter('payload is missing "task_spec_draft"')
    bg = backlog_graph_mod.build_backlog_graph(_backlog_checkpointer(bd))
    config = _backlog_config(draft_id, bd)
    try:
        result = backlog_graph_mod.supply_elicitation(
            bg, config,
            new_personas=body.get("new_personas") or [],
            task_spec_draft=body["task_spec_draft"],
        )
    except ValueError as exc:
        raise _fail(exc)
    if backlog_graph_mod.is_paused(result):
        _echo_json({"draft_id": draft_id, "pending": backlog_graph_mod.pending_request(result)})
    else:
        _echo_json({"draft_id": draft_id, "backlog_entry": result["backlog_entry"]})


@draft_app.command("auto-elicit")
def draft_auto_elicit(
    draft_id: str,
    task: str = typer.Option(
        "Draft the next backlog item for this project.", "--task",
        help="Passed to the harness as its final prompt -- the drafting instructions come from "
             "opencode/prompts/elicitation_auto.txt, not from this string.",
    ),
    timeout: float = typer.Option(1800.0, "--timeout"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Unattended counterpart to `draft elicit`: spawns opencode's
    elicitation-auto agent against a disposable checkout of master
    instead of you doing it by hand, then submits the drafted persona/
    task-spec output automatically. Only reachable while the session is
    paused at await_elicitation -- the common case, since project_id's
    north star is normally already on file by the time this is worth
    running (see `northstar edit` / `bootstrap run-cycle`)."""
    bd = _base_dir(base_dir)
    try:
        result = harness_supervisor.run_elicitation_auto(bd, draft_id, task=task, timeout=timeout)
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    _echo_json({"draft_id": draft_id, "backlog_entry": result["backlog_entry"]})


@draft_app.command("status")
def draft_status(draft_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Where this drafting session is, and the exact call to move it
    forward -- safe to run from a fresh process, any time."""
    bd = _base_dir(base_dir)
    bg = backlog_graph_mod.build_backlog_graph(_backlog_checkpointer(bd))
    config = _backlog_config(draft_id, bd)
    st = status_mod.get_backlog_status(bg, config)
    typer.echo(status_mod.describe_backlog_status(st))
    _echo_json(st)


# ---------------------------------------------------------------------------
# northstar (backlog_graph.update_north_star + northstar_graph.py)
# ---------------------------------------------------------------------------

def _read_north_star_payload(inline: Optional[str], file: Optional[Path]) -> dict:
    """Same text/file/stdin plumbing as _read_json_payload. Accepts
either the bare structured north-star object, or the
{"north_star": {...}} wrapper the drafting prompt outputs --
paste either, verbatim."""
    if inline is not None:
        raw = inline
    elif file is not None:
        raw = file.read_text()
    elif not sys.stdin.isatty():
        raw = sys.stdin.read()
    else:
        raise typer.BadParameter("supply --payload, --file, or pipe JSON on stdin")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise typer.BadParameter(f"not valid JSON: {exc}") from exc
    if isinstance(parsed, dict) and isinstance(parsed.get("north_star"), dict):
        return parsed["north_star"]
    if isinstance(parsed, dict):
        return parsed
    raise typer.BadParameter('expected a structured north-star JSON object, or a {"north_star": {...}} wrapper')


@northstar_app.command("edit")
def northstar_edit(
    project_id: str,
    payload: Optional[str] = typer.Option(None, "--payload", help='The structured north star, or a {"north_star": {...}} wrapper'),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, help="Read from a file instead of --payload/stdin"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Directly overwrite a project's north star with the structured
shape (capabilities/invariants/qualities/boundaries/delivery +
acceptance_criteria). No interrupt, no drafting session -- a
validated write, same shape of operation as `observation log`. Also
how an older project's plain-string north_star.json moves onto this
shape -- see backlog_graph.update_north_star's docstring."""
    bd = _base_dir(base_dir)
    north_star = _read_north_star_payload(payload, file)
    try:
        result = backlog_graph_mod.update_north_star(bd, project_id, north_star)
    except (ValueError, FileNotFoundError) as exc:
        raise _fail(exc)
    _echo_json({"project_id": project_id, "north_star": result})


def _northstar_checkpointer(base_dir: Path):
    return northstar_graph_mod.build_northstar_checkpointer(str(base_dir / "northstar.db"))


def _northstar_audit_config(project_id: str, audit_id: str, base_dir: Path) -> dict:
    return {
        "configurable": {"thread_id": f"{project_id}/northstar-{audit_id}", "base_dir": str(base_dir)},
        "metadata": {"project_id": project_id, "audit_id": audit_id},
    }


@northstar_app.command("audit-start")
def northstar_audit_start(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Begin a north-star audit against the project's current master
HEAD -- checks the promoted, accumulated project state against
NorthStar.acceptance_criteria, reusing the same await_evaluation_
plan -> evaluate mechanism a run uses. Requires a structured
north star with acceptance_criteria already on file (`northstar
edit` first, if not). Prints 'audit_id' -- every other `northstar
audit-*` command needs it, and it has no other way to be recovered,
so save it."""
    bd = _base_dir(base_dir)
    ng = northstar_graph_mod.build_northstar_graph(_northstar_checkpointer(bd))
    try:
        result, config = northstar_graph_mod.start_northstar_audit(ng, project_id=project_id, base_dir=bd)
    except (FileNotFoundError, ValueError) as exc:
        raise _fail(exc)
    audit_id = config["metadata"]["audit_id"]
    _echo_json({"audit_id": audit_id, "pending": northstar_graph_mod.pending_interrupt(result)})


@northstar_app.command("audit-submit-plan")
def northstar_audit_submit_plan(
    project_id: str,
    audit_id: str,
    payload: Optional[str] = typer.Option(None, "--payload", help='Full EvaluationPlan JSON: {"source_commit": "...", "criteria": [...]} -- an empty criteria list runs a full agentic pass on everything'),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, help="Read from a file instead of --payload/stdin"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Submit a compiled evaluation plan for a pending audit, then run
the audit's evaluation pass against the disposable audit worktree."""
    bd = _base_dir(base_dir)
    ng = northstar_graph_mod.build_northstar_graph(_northstar_checkpointer(bd))
    config = _northstar_audit_config(project_id, audit_id, bd)
    plan = _read_json_payload(payload, file)
    if "source_commit" not in plan:
        state = ng.get_state(config).values
        plan["source_commit"] = state.get("source_commit")
    try:
        northstar_graph_mod.submit_northstar_plan(ng, config, plan)
    except ValueError as exc:
        raise _fail(exc)
    except FileNotFoundError as exc:
        if "promptfoo" in str(exc):
            raise _fail(RuntimeError(
                f"{exc} -- at least one criterion in this plan still routes to a full agentic pass, "
                "which shells out to `promptfoo`; install it with `npm install -g promptfoo`"
            ))
        raise _fail(exc)
    state = ng.get_state(config).values
    _echo_json({"audit_id": audit_id, "evaluation_findings": state.get("evaluation_findings")})


@northstar_app.command("audit-submit-findings")
def northstar_audit_submit_findings(
    project_id: str,
    audit_id: str,
    payload: Optional[str] = typer.Option(None, "--payload", help='Full findings JSON: {"findings": [{"acceptance_criterion_id": ..., "pass": ..., "reason": ...}, ...]} -- one entry per criterion id the pending interrupt listed under criteria_needing_cloud_grading, no more and no fewer'),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, help="Read from a file instead of --payload/stdin"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Submit an external grader's verdicts for a pending audit paused at
await_cloud_findings (see `northstar audit-status`), then run the
audit's evaluation pass for everything else. persona_id/commit_sha/
grading_provider are filled in automatically for a finding that leaves
them out."""
    bd = _base_dir(base_dir)
    ng = northstar_graph_mod.build_northstar_graph(_northstar_checkpointer(bd))
    config = _northstar_audit_config(project_id, audit_id, bd)
    body = _read_json_payload(payload, file)
    findings = body.get("findings", body if isinstance(body, list) else [])
    try:
        northstar_graph_mod.submit_northstar_findings(ng, config, findings)
    except ValueError as exc:
        raise _fail(exc)
    state = ng.get_state(config).values
    _echo_json({"audit_id": audit_id, "evaluation_findings": state.get("evaluation_findings")})


@northstar_app.command("audit-auto-eval-plan")
def northstar_audit_auto_eval_plan(
    project_id: str,
    audit_id: str,
    task: str = typer.Option(
        "Compile the evaluation plan for this north-star audit.", "--task",
        help="Passed to the harness as its final prompt -- the investigation instructions come from "
             "opencode/prompts/eval_plan_auto_northstar.txt, not from this string.",
    ),
    timeout: float = typer.Option(1800.0, "--timeout"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Unattended counterpart to `northstar audit-submit-plan`: spawns
    opencode's eval-plan-auto-northstar agent against the audit's
    disposable checkout, then submits the compiled plan and runs the
    audit's evaluation pass automatically."""
    bd = _base_dir(base_dir)
    try:
        harness_supervisor.run_northstar_eval_plan_auto(bd, project_id, audit_id, task=task, timeout=timeout)
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    ng = northstar_graph_mod.build_northstar_graph(_northstar_checkpointer(bd))
    config = _northstar_audit_config(project_id, audit_id, bd)
    state = ng.get_state(config).values
    _echo_json({"audit_id": audit_id, "evaluation_findings": state.get("evaluation_findings")})


@northstar_app.command("audit-status")
def northstar_audit_status(project_id: str, audit_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Where an audit is, and the exact call to move it forward -- safe
to run from a fresh process, any time."""
    bd = _base_dir(base_dir)
    ng = northstar_graph_mod.build_northstar_graph(_northstar_checkpointer(bd))
    config = _northstar_audit_config(project_id, audit_id, bd)
    st = status_mod.get_northstar_audit_status(ng, config)
    typer.echo(status_mod.describe_northstar_audit_status(st))
    _echo_json(st)


@northstar_app.command("audit-list")
def northstar_audit_list(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Every audit this project has any committed trace of, newest
    first -- status.list_audits_for_project's own real primitive."""
    bd = _base_dir(base_dir)
    audits = status_mod.list_audits_for_project(bd, project_id)
    if not audits:
        typer.echo(f"(no audits on file yet for {project_id!r})")
        return
    for a in audits:
        score_str = f"{a['passed']}/{a['total']}" if a["score"] is not None else "n/a"
        typer.echo(f"{a['audit_id']:24} [{a['status']:>11}]  score={score_str:8} as_of={a['as_of']}")
    _echo_json({"audits": audits})


@northstar_app.command("project-score")
def northstar_project_score(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """A project's two independent trust signals side by side: the
    latest finished audit's pass rate, and every calibration cycle on
    file (agreement_score + kappa, per run + persona). Deliberately not
    fused into one number -- see status.get_project_score for why."""
    bd = _base_dir(base_dir)
    score = status_mod.get_project_score(bd, project_id)
    typer.echo(status_mod.describe_project_score(score))
    _echo_json(score)


# ---------------------------------------------------------------------------
# findings (review.py) -- human agree/disagree, non-blocking
# ---------------------------------------------------------------------------

def _resolve_run_target(base_dir: Path, project_id: str, run_number: int) -> Path:
    """A run's own worktree -- never cleaned up by promote() (see
git_ops.promote_run's docstring: "leaves the worktree/branch in
place afterward"), so it's always the canonical, never-overwritten
home for that specific run's own .outer_loop/ files, whether or not
it was later promoted, and regardless of how many later runs have
since promoted on top of it (master's own .outer_loop/task_spec.json
etc only ever reflect the *latest* promoted run, so reading from
master here would silently return the wrong run's data for anything
but the most recent one)."""
    return base_dir / "worktrees" / project_id / f"run-{run_number}"


@findings_app.command("review-run")
def findings_review_run(
    project_id: str,
    run_number: int,
    criterion: str = typer.Option(..., "--criterion", help="acceptance_criterion_id"),
    human_pass: bool = typer.Option(..., "--pass/--fail", help="The human reviewer's own independent verdict"),
    verdict: str = typer.Option(..., "--verdict", help='"agree" or "disagree" with the judge'),
    reasoning_agree: Optional[bool] = typer.Option(
        None, "--reasoning-agree/--reasoning-disagree",
        help="Optional, independent of --pass/--verdict: does the judge's STATED REASON hold up, "
             "not just its verdict? Catches the agree-on-verdict-for-the-wrong-reason case -- see "
             "state.FindingReview's reasoning_agree docstring. Omit for no opinion (default).",
    ),
    note: str = typer.Option("", "--note"),
    reviewer: str = typer.Option("", "--reviewer"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Record a human's pass/fail + agree/disagree on one criterion's
finding from a run. Non-blocking -- never affects the run's own
outcome; purely an annotation for later golden-set/calibration use
(see `golden capture-from-review-run`). No score involved on
purpose -- see review.py / state.FindingReview."""
    bd = _base_dir(base_dir)
    target = _resolve_run_target(bd, project_id, run_number)
    findings_path = target / git_ops.OUTER_LOOP_DIR / "evaluation_findings.json"
    if not findings_path.exists():
        raise _fail(FileNotFoundError(f"no evaluation_findings.json for {project_id}/run-{run_number} at {findings_path}"))
    findings = json.loads(findings_path.read_text())
    match = next((f for f in findings if f["acceptance_criterion_id"] == criterion), None)
    if match is None:
        raise _fail(ValueError(f"no finding for criterion {criterion!r} in {project_id}/run-{run_number}"))
    try:
        result = review_mod.record_review(
            target, scope="run", scope_id=f"run-{run_number}", acceptance_criterion_id=criterion,
            commit_sha=match.get("commit_sha") or "unknown", human_pass=human_pass, verdict=verdict,
            reasoning_agree=reasoning_agree, note=note, reviewer=reviewer,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise _fail(exc)
    _echo_json(result)


@findings_app.command("review-audit")
def findings_review_audit(
    project_id: str,
    audit_id: str,
    criterion: str = typer.Option(..., "--criterion", help="acceptance_criterion_id"),
    human_pass: bool = typer.Option(..., "--pass/--fail", help="The human reviewer's own independent verdict"),
    verdict: str = typer.Option(..., "--verdict", help='"agree" or "disagree" with the judge'),
    reasoning_agree: Optional[bool] = typer.Option(
        None, "--reasoning-agree/--reasoning-disagree",
        help="Optional, independent of --pass/--verdict -- see `findings review-run`'s own help.",
    ),
    note: str = typer.Option("", "--note"),
    reviewer: str = typer.Option("", "--reviewer"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Same as `findings review-run`, for a north-star audit's finding
instead of a run's."""
    bd = _base_dir(base_dir)
    ws = bd / "workspace" / project_id
    findings_path = ws / git_ops.OUTER_LOOP_DIR / "audits" / audit_id / "findings.json"
    if not findings_path.exists():
        raise _fail(FileNotFoundError(f"no findings.json for {project_id}/{audit_id} at {findings_path}"))
    findings = json.loads(findings_path.read_text())
    match = next((f for f in findings if f["acceptance_criterion_id"] == criterion), None)
    if match is None:
        raise _fail(ValueError(f"no finding for criterion {criterion!r} in {project_id}/{audit_id}"))
    try:
        result = review_mod.record_review(
            ws, scope="audit", scope_id=audit_id, acceptance_criterion_id=criterion,
            commit_sha=match.get("commit_sha") or "unknown", human_pass=human_pass, verdict=verdict,
            reasoning_agree=reasoning_agree, note=note, reviewer=reviewer,
        )
    except (ValueError, FileNotFoundError) as exc:
        raise _fail(exc)
    _echo_json(result)


@findings_app.command("list-reviews-run")
def findings_list_reviews_run(project_id: str, run_number: int, base_dir: Optional[Path] = BaseDirOption):
    # Filtered by (scope, scope_id), not just "every review file under this
    # worktree": a run's worktree is cut from master's CURRENT HEAD, so if
    # any north-star audit reviews already existed on master before this run
    # started, its worktree's own .outer_loop/reviews/ inherits copies of
    # those files too -- without this filter they'd show up here as if they
    # were this run's own reviews, which they aren't.
    bd = _base_dir(base_dir)
    scope_id = f"run-{run_number}"
    reviews = [
        r for r in review_mod.list_reviews(_resolve_run_target(bd, project_id, run_number))
        if r["scope"] == "run" and r["scope_id"] == scope_id
    ]
    _echo_json(reviews)


@findings_app.command("list-reviews-audit")
def findings_list_reviews_audit(project_id: str, audit_id: str, base_dir: Optional[Path] = BaseDirOption):
    bd = _base_dir(base_dir)
    reviews = [r for r in review_mod.list_reviews(bd / "workspace" / project_id) if r["scope_id"] == audit_id]
    _echo_json(reviews)


# ---------------------------------------------------------------------------
# backlog (read-only)
# ---------------------------------------------------------------------------

@backlog_app.command("list")
def backlog_list(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Every drafted, run-ready backlog entry for a project, newest first."""
    bd = _base_dir(base_dir)
    entries = backlog_graph_mod.list_backlog(bd, project_id)
    if not entries:
        typer.echo(f"(no backlog entries yet for {project_id!r})")
        return
    for e in entries:
        typer.echo(f"{e['task_spec_id']:44} [{e['confidence']:>6}]  {e['objective_summary']}")


@backlog_app.command("kanban")
def backlog_kanban(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Every backlog entry, bucketed by its most recent run's lifecycle:
    todo -> in_progress -> (done | failed). See status.get_backlog_kanban
    for exactly how the column is derived (never a stored field -- always
    recomputed from run_meta.json + checkpoint state)."""
    bd = _base_dir(base_dir)
    kanban = status_mod.get_backlog_kanban(bd, project_id)
    typer.echo(status_mod.describe_backlog_kanban(kanban))
    _echo_json(kanban)


# ---------------------------------------------------------------------------
# observation (backlog_graph.py) -- plain facts, not a graph node
# ---------------------------------------------------------------------------

@observation_app.command("log")
def observation_log(
    project_id: str,
    summary: str = typer.Option(..., "--summary", help="What was observed"),
    run_id: Optional[str] = typer.Option(None, "--run", help='Which run this concerns, e.g. "my-project/run-1"'),
    evidence: Optional[str] = typer.Option(None, "--evidence", help="Freeform JSON: links, quotes, metrics, ..."),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, help="Read --evidence JSON from a file instead"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Record one piece of real-world signal about a promoted run. Not a
    drafting-session step -- no draft_id, nothing to resume -- just a
    fact written straight to the project's git history, ready to paste
    into an observation-feedback drafting session later (see `draft
    start` / the observation-feedback system prompt)."""
    bd = _base_dir(base_dir)
    ev = None
    if evidence is not None or file is not None:
        ev = _read_json_payload(evidence, file)
    try:
        obs = backlog_graph_mod.log_observation(bd, project_id, summary=summary, run_id=run_id, evidence=ev)
    except (ValueError, FileNotFoundError) as exc:
        raise _fail(exc)
    _fies_capture(bd, "user.observation", {
        "observation_id": obs.get("observation_id"),
        "summary_sha256": hashlib.sha256(str(obs.get("summary", "")).encode()).hexdigest(),
        "evidence_item_count": len(obs.get("evidence", {}) or {}),
        "content_omitted_for_privacy": True,
    }, project_id=project_id, run_id=run_id)
    _echo_json(obs)


@observation_app.command("list")
def observation_list(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Every observation on file for a project, newest first."""
    bd = _base_dir(base_dir)
    obs = backlog_graph_mod.list_observations(bd, project_id)
    if not obs:
        typer.echo(f"(no observations yet for {project_id!r})")
        return
    for o in obs:
        run_note = f" [{o['run_id']}]" if o.get("run_id") else ""
        typer.echo(f"{o['observation_id']:40}{run_note}  {o['summary']}")


# ---------------------------------------------------------------------------
# run (graph.py)
# ---------------------------------------------------------------------------

@run_app.command("start")
def run_start(
    project_id: str,
    task_spec_id: str,
    run_number: Optional[int] = typer.Option(None, help="Defaults to one past the highest existing run-N for this project"),
    disable_evaluation_plan: bool = typer.Option(
        False, "--disable-evaluation-plan",
        help="Opt out: skip the await_evaluation_plan pause and evaluate "
             "every criterion with a full agentic pass. By default a run pauses "
             "once more after check_precondition so evaluate can route criteria "
             "through the cheapest sufficient check.",
    ),
    llm_provider: Optional[str] = typer.Option(None, "--llm-provider"),
    llm_model: Optional[str] = typer.Option(None, "--llm-model"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Cut a worktree from a selected backlog entry, run the deterministic
    prepare_run step, pause at await_inner_loop."""
    bd = _base_dir(base_dir)
    rn = run_number if run_number is not None else _next_run_number(bd, project_id)
    g = graph_mod.build_graph(_run_checkpointer(bd))
    try:
        result, config = graph_mod.start_run(
            g, project_id=project_id, run_number=rn, base_dir=bd, task_spec_id=task_spec_id,
            llm_provider=llm_provider, llm_model=llm_model,
            enable_evaluation_plan=not disable_evaluation_plan,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise _fail(exc)
    state = g.get_state(config).values
    pending_spec = graph_mod.pending_task_spec(result) or {}
    _fies_capture(bd, "inner_loop.run_started", {
        "run_number": rn, "task_spec_id": pending_spec.get("task_spec_id"),
        "task_spec_version": pending_spec.get("version"),
        "acceptance_criterion_count": len(pending_spec.get("acceptance_criteria", []) or []),
        "objective_sha256": hashlib.sha256(str(pending_spec.get("objective_summary", "")).encode()).hexdigest(),
        "run_branch": state.get("run_branch"), "content_omitted_for_privacy": True,
    }, project_id=project_id, run_id=f"{project_id}/run-{rn}", goal_version=str(pending_spec.get("version", "")))
    _echo_json({
        "run_number": rn,
        "worktree_path": state["worktree_path"],
        "run_branch": state["run_branch"],
        "task_spec": graph_mod.pending_task_spec(result),
    })


@run_app.command("resume")
def run_resume(
    project_id: str,
    run_number: int,
    harness_used: Optional[str] = typer.Option(None, "--harness-used"),
    commit_sha: Optional[str] = typer.Option(None, "--commit-sha", help="Defaults to HEAD of this run's worktree"),
    gate: Optional[str] = typer.Option(None, "--gate", help='"passed" or "failed" (inner_loop_gate_status)'),
    payload: Optional[str] = typer.Option(None, "--payload", help="Full submission JSON, instead of the flags above"),
    file: Optional[Path] = typer.Option(None, "--file", exists=True),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Submit the harness's work. commit_sha and submitted_at are filled
    in automatically when not given; harness_used and --gate are not."""
    bd = _base_dir(base_dir)
    g = graph_mod.build_graph(_run_checkpointer(bd))
    config = _run_config(project_id, run_number, bd)

    if payload is not None or file is not None:
        submission = _read_json_payload(payload, file)
    else:
        if harness_used is None:
            raise typer.BadParameter("--harness-used is required unless --payload/--file is given")
        if gate not in ("passed", "failed"):
            raise typer.BadParameter('--gate must be "passed" or "failed"')
        state = g.get_state(config).values
        submission = {
            "harness_used": harness_used,
            "commit_sha": commit_sha or git_ops.get_commit_sha(Path(state["worktree_path"])),
            "inner_loop_gate_status": gate,
        }
    submission.setdefault("submitted_at", datetime.now(timezone.utc).isoformat())

    try:
        result = graph_mod.resume_run(g, config, submission)
    except ValueError as exc:
        raise _fail(exc)
    except FileNotFoundError as exc:
        if "promptfoo" in str(exc):
            raise _fail(RuntimeError(
                f"{exc} -- evaluation shells out to the `promptfoo` CLI; "
                "install it with `npm install -g promptfoo`, or pass a "
                "custom evaluation_runner via the Python API instead of this CLI"
            ))
        raise _fail(exc)

    state = g.get_state(config).values
    _fies_capture(bd, "inner_loop.run_submitted", {
        "harness_used": submission.get("harness_used"),
        "commit_sha": submission.get("commit_sha"),
        "inner_loop_gate_status": submission.get("inner_loop_gate_status"),
        "outcome": state.get("outcome"),
        "phase": "paused" if graph_mod.is_paused(result) else "finished",
    }, project_id=project_id, run_id=f"{project_id}/run-{run_number}", artifact_id=submission.get("commit_sha"))
    if graph_mod.is_paused(result):
        _echo_json({"phase": "retry", "task_spec": graph_mod.pending_task_spec(result)})
    elif state.get("outcome") == "escalated":
        _echo_json({"phase": "escalated", "escalation": state.get("escalation")})
    else:
        _echo_json({"phase": "finished", "outcome": state.get("outcome")})


@run_app.command("submit-evaluation-plan")
def run_submit_evaluation_plan(
    project_id: str,
    run_number: int,
    payload: Optional[str] = typer.Option(None, "--payload", help='Full EvaluationPlan JSON: {"source_commit": "...", "criteria": [...]}'),
    file: Optional[Path] = typer.Option(None, "--file", exists=True, help="Read from a file instead of --payload/stdin"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Submit a compiled evaluation plan at await_evaluation_plan --
    reached on every run unless started with --disable-evaluation-plan.
    A separate command from `run resume` on purpose: this stage pauses on
    a differently-shaped payload (EvaluationPlan, not ArtifactSubmission),
    so it gets its own resume path instead of overloading that one.
    source_commit is filled in automatically (the worktree's current
    HEAD) if omitted."""
    bd = _base_dir(base_dir)
    g = graph_mod.build_graph(_run_checkpointer(bd))
    config = _run_config(project_id, run_number, bd)

    plan = _read_json_payload(payload, file)
    if "source_commit" not in plan:
        state = g.get_state(config).values
        plan["source_commit"] = git_ops.get_commit_sha(Path(state["worktree_path"]))

    try:
        result = graph_mod.resume_evaluation_plan(g, config, plan)
    except ValueError as exc:
        raise _fail(exc)
    except FileNotFoundError as exc:
        if "promptfoo" in str(exc):
            raise _fail(RuntimeError(
                f"{exc} -- at least one criterion in this plan still routes to a full "
                "agentic pass, which shells out to `promptfoo`; install it with "
                "`npm install -g promptfoo`, or pass a custom evaluation_runner via "
                "the Python API instead of this CLI"
            ))
        raise _fail(exc)

    state = g.get_state(config).values
    _fies_capture(bd, "inner_loop.evaluation_plan_submitted", {
        "source_commit": plan.get("source_commit"),
        "criterion_count": len(plan.get("criteria", []) or []),
        "outcome": state.get("outcome"),
    }, project_id=project_id, run_id=f"{project_id}/run-{run_number}", artifact_id=plan.get("source_commit"))
    if graph_mod.is_paused(result):
        _echo_json({"phase": "retry", "task_spec": graph_mod.pending_task_spec(result)})
    elif state.get("outcome") == "escalated":
        _echo_json({"phase": "escalated", "escalation": state.get("escalation")})
    else:
        _echo_json({"phase": "finished", "outcome": state.get("outcome")})


def _fail_supervisor(exc: "harness_supervisor.SupervisorError") -> "typer.Exit":
    # Distinct from _fail(): a SupervisorError already carries a
    # complete, human-facing explanation of exactly what stopped
    # (blocked report, missing binary, timeout, wrong pause point) --
    # nothing to add here, just surface it as a CLI failure rather than
    # a Python traceback.
    typer.echo(str(exc), err=True)
    return typer.Exit(code=1)


@run_app.command("auto-inner-loop")
def run_auto_inner_loop(
    project_id: str,
    run_number: int,
    task: str = typer.Option(
        "Do the work described in .outer_loop/task_spec.json.", "--task",
        help="Passed to the harness as its final prompt -- the long-form role instructions come from "
             "opencode/prompts/inner_loop_auto.txt, not from this string.",
    ),
    timeout: float = typer.Option(1800.0, "--timeout", help="Seconds before giving up on the harness process"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Unattended counterpart to `run resume`: spawns a coding-agent
    harness (opencode's inner-loop-auto agent) against the worktree
    instead of you doing it by hand, then submits its result
    automatically. Only reachable while the run is paused at
    await_inner_loop."""
    bd = _base_dir(base_dir)
    try:
        result = harness_supervisor.run_inner_loop_auto(bd, project_id, run_number, task=task, timeout=timeout)
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    g = graph_mod.build_graph(_run_checkpointer(bd))
    config = _run_config(project_id, run_number, bd)
    state = g.get_state(config).values
    if graph_mod.is_paused(result):
        _echo_json({"phase": "retry", "task_spec": graph_mod.pending_task_spec(result)})
    elif state.get("outcome") == "escalated":
        _echo_json({"phase": "escalated", "escalation": state.get("escalation")})
    else:
        _echo_json({"phase": "finished", "outcome": state.get("outcome")})


@run_app.command("auto-eval-plan")
def run_auto_eval_plan(
    project_id: str,
    run_number: int,
    task: str = typer.Option(
        "Compile the evaluation plan for this run's task_spec.", "--task",
        help="Passed to the harness as its final prompt -- the investigation instructions come from "
             "opencode/prompts/eval_plan_auto_run.txt, not from this string.",
    ),
    timeout: float = typer.Option(1800.0, "--timeout"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Unattended counterpart to `run submit-evaluation-plan`: spawns a
    read-only investigating harness against the worktree instead of you
doing it by hand, then submits the compiled plan automatically. Only
    reachable while the run is paused at await_evaluation_plan."""
    bd = _base_dir(base_dir)
    try:
        result = harness_supervisor.run_eval_plan_auto(bd, project_id, run_number, task=task, timeout=timeout)
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    g = graph_mod.build_graph(_run_checkpointer(bd))
    config = _run_config(project_id, run_number, bd)
    state = g.get_state(config).values
    if graph_mod.is_paused(result):
        _echo_json({"phase": "retry", "task_spec": graph_mod.pending_task_spec(result)})
    elif state.get("outcome") == "escalated":
        _echo_json({"phase": "escalated", "escalation": state.get("escalation")})
    else:
        _echo_json({"phase": "finished", "outcome": state.get("outcome")})


@run_app.command("drive")
def run_drive(
    project_id: str,
    run_number: int,
    max_retries: int = typer.Option(3, "--max-retries", help="await_inner_loop coding attempts before stopping and leaving the run paused for a human"),
    timeout: float = typer.Option(1800.0, "--timeout", help="Per-harness-call timeout in seconds"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Drives an already-started run all the way to a terminal outcome
    (promoted/escalated), calling `auto-inner-loop`/`auto-eval-plan`
    automatically across however many retry cycles the run needs, up to
    --max-retries coding attempts. Never steers past an escalation into
    a fresh run -- see harness_supervisor.drive_run_to_outcome's own
docstring for why that's a deliberate boundary, not a gap."""
    bd = _base_dir(base_dir)
    try:
        outcome = harness_supervisor.drive_run_to_outcome(
            bd, project_id, run_number, max_retries=max_retries, timeout=timeout
        )
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    _echo_json(outcome)


@run_app.command("status")
def run_status(project_id: str, run_number: int, base_dir: Optional[Path] = BaseDirOption):
    """Where a run is, and the exact call to move it forward -- safe to
    run from a fresh process, any time."""
    bd = _base_dir(base_dir)
    g = graph_mod.build_graph(_run_checkpointer(bd))
    config = _run_config(project_id, run_number, bd)
    st = status_mod.get_status(g, config)
    typer.echo(status_mod.describe_status(st))
    _echo_json(st)


# ---------------------------------------------------------------------------
# golden (golden.py) -- capture only; see golden.py's docstring for the
# escalation-eligibility decision and outer_loop_golden_set_design.md for
# why `golden run` (scoring a captured suite) isn't built yet
# ---------------------------------------------------------------------------

def _parse_corrections(raw: List[str]) -> dict[str, tuple[bool, str]]:
    """Each --correction is "<criterion_id>:<pass|fail>:<reason>" --
    reason may itself contain colons, so only the first two are split
    on."""
    corrections: dict[str, tuple[bool, str]] = {}
    for item in raw:
        parts = item.split(":", 2)
        if len(parts) != 3:
            raise typer.BadParameter(
                f'--correction {item!r} must look like "<criterion_id>:<pass|fail>:<reason>"'
            )
        cid, verdict, reason = parts
        if verdict not in ("pass", "fail"):
            raise typer.BadParameter(f'--correction {item!r}: verdict must be "pass" or "fail", got {verdict!r}')
        corrections[cid] = (verdict == "pass", reason)
    return corrections


@golden_app.command("capture")
def golden_capture(
    project_id: str,
    run_number: int,
    case_id: Optional[str] = typer.Option(
        None, "--case-id", help="Defaults to golden-<project_id>-run<run_number>-<commit[:7]>"
    ),
    correction: List[str] = typer.Option(
        [], "--correction",
        help='Override the evaluator\'s own verdict for one criterion where a human disagrees: '
             '"<criterion_id>:<pass|fail>:<reason>", repeatable. Omit entirely to accept the '
             "evaluator's findings as the golden answer -- the common case.",
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite if this case_id already exists on disk"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Capture a GoldenCase from a finished run's own final task_spec +
evaluation findings. Works for any promoted run; for an escalated
run, only if that escalation's trigger_reason still carries a real
per-criterion verdict (today: stylistic_only_spec_delta only --
tamper/malformed-output escalations are refused, on purpose, see
golden.py). Writes and commits
workspace/<project_id>/.outer_loop/golden/<case_id>.json."""
    bd = _base_dir(base_dir)
    corrections = _parse_corrections(correction) if correction else None
    g = graph_mod.build_graph(_run_checkpointer(bd))
    config = _run_config(project_id, run_number, bd)
    try:
        golden_case, path = golden_mod.capture_from_run(
            g, config,
            project_id=project_id, run_number=run_number, base_dir=bd,
            case_id=case_id, corrections=corrections, force=force,
        )
    except (FileNotFoundError, FileExistsError, golden_mod.GoldenCaptureNotEligible) as exc:
        raise _fail(exc)
    _echo_json({"path": str(path), "golden_case": golden_case})


def _latest_review(target: Path, criterion: str, *, scope_id: Optional[str] = None) -> Optional[dict]:
    reviews = review_mod.reviews_for_criterion(target, criterion, scope_id=scope_id)
    return reviews[0] if reviews else None  # list_reviews sorts newest first


@golden_app.command("capture-from-review-run")
def golden_capture_from_review_run(
    project_id: str,
    run_number: int,
    criterion: str = typer.Option(..., "--criterion", help="acceptance_criterion_id"),
    case_id: Optional[str] = typer.Option(None, "--case-id"),
    artifact_ref: Optional[str] = typer.Option(
        None, "--artifact-ref",
        help='Optional JSON, e.g. \'{"kind": "screenshot", "path": "renders/x.png"}\' -- a pointer to '
             "the actual artifact a human judged against, for qualitative/stylistic criteria.",
    ),
    force: bool = typer.Option(False, "--force"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Capture a golden case from one human-reviewed run finding, using
the human's own verdict as the golden answer -- a second, independent
path into golden/ alongside `golden capture`, not gated by that
command's escalation-eligibility rules (see golden.
capture_run_golden_from_review's docstring). Uses the most recently
recorded review for this criterion; run `findings review-run` first
if there isn't one yet. Refuses (does not capture) if that review's
verdict agrees but its reasoning_agree is explicitly False -- see
golden.GoldenCaptureReasoningMismatch."""
    bd = _base_dir(base_dir)
    target = _resolve_run_target(bd, project_id, run_number)
    task_spec_path = target / git_ops.OUTER_LOOP_DIR / "task_spec.json"
    findings_path = target / git_ops.OUTER_LOOP_DIR / "evaluation_findings.json"
    if not task_spec_path.exists() or not findings_path.exists():
        raise _fail(FileNotFoundError(f"no task_spec.json/evaluation_findings.json for {project_id}/run-{run_number}"))
    task_spec = json.loads(task_spec_path.read_text())
    findings = json.loads(findings_path.read_text())
    finding = next((f for f in findings if f["acceptance_criterion_id"] == criterion), None)
    if finding is None:
        raise _fail(ValueError(f"no finding for criterion {criterion!r} in {project_id}/run-{run_number}"))
    review = _latest_review(target, criterion)
    if review is None:
        raise _fail(ValueError(f"no review recorded for criterion {criterion!r} -- run `findings review-run` first"))

    resolved_case_id = case_id or f"golden-review-{project_id}-run{run_number}-{criterion}-{review['commit_sha'][:7]}"
    try:
        record = golden_mod.capture_run_golden_from_review(
            case_id=resolved_case_id, source_commit=review["commit_sha"],
            task_spec=task_spec, review=review, finding=finding,
            artifact_ref=json.loads(artifact_ref) if artifact_ref else None,
        )
        golden_case, path = golden_mod.write_golden_from_review(bd, project_id, scope="run", golden_record=record, force=force)
    except (FileExistsError, golden_mod.GoldenCaptureNotEligible) as exc:
        raise _fail(exc)
    _echo_json({"path": str(path), "golden_case": golden_case})


@golden_app.command("capture-from-review-audit")
def golden_capture_from_review_audit(
    project_id: str,
    audit_id: str,
    criterion: str = typer.Option(..., "--criterion", help="acceptance_criterion_id"),
    case_id: Optional[str] = typer.Option(None, "--case-id"),
    artifact_ref: Optional[str] = typer.Option(
        None, "--artifact-ref", help="Optional JSON -- see `golden capture-from-review-run`'s own help.",
    ),
    force: bool = typer.Option(False, "--force"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """North-star equivalent of `golden capture-from-review-run` -- see
golden.capture_northstar_golden_from_review's docstring for why this
writes a separate shape under golden/northstar/ rather than reusing
GoldenCase's own shape. Same GoldenCaptureReasoningMismatch refusal."""
    bd = _base_dir(base_dir)
    ws = bd / "workspace" / project_id
    findings_path = ws / git_ops.OUTER_LOOP_DIR / "audits" / audit_id / "findings.json"
    north_star_path = ws / git_ops.OUTER_LOOP_DIR / "north_star.json"
    if not findings_path.exists() or not north_star_path.exists():
        raise _fail(FileNotFoundError(f"no findings.json/north_star.json for {project_id}/{audit_id}"))
    findings = json.loads(findings_path.read_text())
    finding = next((f for f in findings if f["acceptance_criterion_id"] == criterion), None)
    if finding is None:
        raise _fail(ValueError(f"no finding for criterion {criterion!r} in {project_id}/{audit_id}"))
    north_star_value = json.loads(north_star_path.read_text())["north_star"]
    crit = next((c for c in (north_star_value.get("acceptance_criteria") or []) if c["id"] == criterion), None)
    if crit is None:
        raise _fail(ValueError(f"no north-star acceptance criterion {criterion!r} on file for {project_id}"))
    review = _latest_review(ws, criterion, scope_id=audit_id)
    if review is None:
        raise _fail(ValueError(f"no review recorded for criterion {criterion!r} on {audit_id} -- run `findings review-audit` first"))

    resolved_case_id = case_id or f"golden-review-{project_id}-{audit_id}-{criterion}-{review['commit_sha'][:7]}"
    try:
        record = golden_mod.capture_northstar_golden_from_review(
            case_id=resolved_case_id, source_commit=review["commit_sha"], audit_id=audit_id,
            criterion=crit, review=review, finding=finding,
            artifact_ref=json.loads(artifact_ref) if artifact_ref else None,
        )
        golden_case, path = golden_mod.write_golden_from_review(bd, project_id, scope="audit", golden_record=record, force=force)
    except (FileExistsError, golden_mod.GoldenCaptureNotEligible) as exc:
        raise _fail(exc)
    _echo_json({"path": str(path), "golden_case": golden_case})


# ---------------------------------------------------------------------------
# golden run -- shadow-mode replay against the frozen set (golden_runner.py)
# ---------------------------------------------------------------------------

@golden_app.command("run")
def golden_run(
    project_id: str,
    scope: str = typer.Option("run", "--scope", help='"run" (golden/) or "audit" (golden/northstar/)'),
    case_id: List[str] = typer.Option(None, "--case-id", help="Replay only these case_ids; omit to replay every case on file"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Shadow-mode replay of every (or --case-id-selected) GoldenCase on
file for a project, against the real evaluator (evaluation_runner.
run_promptfoo_eval) -- outer_loop_golden_set_design.md's `outer-loop
golden run`, the one piece of that design doc previously marked
"deliberately not built yet." Nothing written into any run/audit
state; each case's own source_commit is checked out into a disposable
worktree, scored, then removed. Pipe the JSON output to a file to use
as --before/--after input to `calibration diff`."""
    bd = _base_dir(base_dir)
    try:
        report = golden_runner_mod.replay_golden_set(
            bd, project_id, evaluation_runner_mod.run_promptfoo_eval,
            scope=scope, case_ids=list(case_id) or None,
        )
    except FileNotFoundError as exc:
        raise _fail(exc)
    _echo_json(report)


# ---------------------------------------------------------------------------
# calibration (calibration.py / calibration_graph.py) -- real_observations
# vs. evaluation_findings for one run's own persona, on demand; see
# calibration.py's module docstring for the batching-scope decision
# (every observation on file for the run, every time -- no "since last
# cycle" pointer exists yet) and calibration_graph.py's for why kappa is
# reported alongside agreement_score rather than instead of it.
# ---------------------------------------------------------------------------

@calibration_app.command("run")
def calibration_run(
    project_id: str,
    run_number: int,
    persona_id: str = typer.Option(..., "--persona-id", help="Which persona in this project's pool to calibrate"),
    min_batch_size: int = typer.Option(8, "--min-batch-size", help="Below this many real_observations, agreement_score/new_persona are skipped (status=insufficient_data); kappa is still computed/reported independently"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Run one calibration cycle: real_observations logged against this
    run vs. its own evaluation_findings at promotion time. Writes a
    git-backed record to
    workspace/<project_id>/.outer_loop/calibration/<cycle_id>.json, and
    -- if the analyst proposes a revision -- appends a new persona
    version to personas.json (existing personas are never edited, only
    added to; see calibration_graph.py's forward-referencing-only rule)."""
    bd = _base_dir(base_dir)
    try:
        record = calibration_mod.run_cycle_for_run(
            bd, project_id, run_number, persona_id=persona_id, min_batch_size=min_batch_size,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise _fail(exc)
    _echo_json(record)


@calibration_app.command("list")
def calibration_list(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Every calibration cycle recorded for a project, newest first."""
    bd = _base_dir(base_dir)
    cycles = calibration_mod.list_cycles(bd, project_id)
    if not cycles:
        typer.echo(f"(no calibration cycles yet for {project_id!r})")
        return
    for c in cycles:
        kappa_str = f"{c['kappa']:.3f}" if c.get("kappa") is not None else "n/a"
        agreement_str = f"{c['agreement_score']:.2f}" if c.get("agreement_score") is not None else "n/a"
        typer.echo(
            f"{c['cycle_id']:44} [{c['status']:>17}]  persona={c['persona_id']}  "
            f"agreement={agreement_str}  kappa={kappa_str}  n_obs={c['observation_count']}"
        )


def _echo_review_bucket(label: str, bucket: dict) -> None:
    kappa_str = f"{bucket['kappa']:.3f}" if bucket.get("kappa") is not None else "n/a"
    agreement_str = f"{bucket['agreement_score']:.2f}" if bucket.get("agreement_score") is not None else "n/a"
    typer.echo(f"    {label:8} n={bucket['count']:<4} agreement={agreement_str:5} kappa={kappa_str}")


@calibration_app.command("from-reviews")
def calibration_from_reviews(project_id: str, audit_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Tally every scope="audit" FindingReview on file for one audit
    into agreement_score + kappa, split into separate "auto"/"human"
    buckets that are never averaged together (see
    calibration.run_review_calibration_for_audit's own docstring for
    why) -- no LLM call, deterministic, safe to re-run any time more
    reviews come in. Writes a git-backed record to
    workspace/<project_id>/.outer_loop/review_calibration/<cycle_id>.json,
    a separate mechanism from `calibration run` (real-observations vs.
    evaluation findings) -- they measure different things and
    deliberately don't share storage."""
    bd = _base_dir(base_dir)
    try:
        record = calibration_mod.run_review_calibration_for_audit(bd, project_id, audit_id)
    except FileNotFoundError as exc:
        raise _fail(exc)
    typer.echo(f"{record['cycle_id']}  audit/{audit_id}")
    _echo_review_bucket("overall", record["overall"])
    _echo_review_bucket("auto", record["auto"])
    _echo_review_bucket("human", record["human"])
    _echo_json(record)


@calibration_app.command("list-reviews")
def calibration_list_reviews(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Every review-calibration record on file for a project, newest
    first -- the `from-reviews` counterpart to `calibration list`."""
    bd = _base_dir(base_dir)
    records = calibration_mod.list_review_calibrations(bd, project_id)
    if not records:
        typer.echo(f"(no review calibrations yet for {project_id!r})")
        return
    for r in records:
        typer.echo(f"{r['cycle_id']:52} scope_id={r['scope_id']}")
        _echo_review_bucket("overall", r["overall"])
        _echo_review_bucket("auto", r["auto"])
        _echo_review_bucket("human", r["human"])


@calibration_app.command("diff")
def calibration_diff_cmd(
    before: Path = typer.Option(..., "--before", help="Path to a `golden run` report JSON, before the change"),
    after: Path = typer.Option(..., "--after", help="Path to a `golden run` report JSON, scored against the SAME frozen set, after the change"),
):
    """Diffs two `golden run` reports into a per-case accept/reject
    decision for whatever changed between them (a policy edit, a
    retrieval change, a prompt revision) -- see calibration_diff.
    compute_calibration_diff's own docstring for why this gates on
    per-case transitions, not the aggregate kappa number alone.
    Typical use: `outer-loop golden run PROJECT > before.json`, make the
    change, `outer-loop golden run PROJECT > after.json`, then this."""
    before_report = json.loads(before.read_text())
    after_report = json.loads(after.read_text())
    diff = calibration_diff_mod.compute_calibration_diff(before_report, after_report)
    _echo_json(diff)


# ---------------------------------------------------------------------------
# policy (policy.py) -- evaluation-policy store: golden_example/lesson
# entries retrieved at audit time (and by golden_runner.py's replay) to
# calibrate a judge against this project's own confirmed examples and
# distilled lessons. See policy.py's module docstring for the project/
# global two-tier storage split.
# ---------------------------------------------------------------------------

@policy_app.command("add")
def policy_add(
    project_id: str,
    entry_type: str = typer.Option(..., "--type", help='"golden_example" or "lesson"'),
    payload: Optional[str] = typer.Option(None, "--payload", help="JSON object with the remaining policy.build_entry fields"),
    file: Optional[Path] = typer.Option(None, "--file"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Build + write one project-scoped evaluation-policy entry.
    `--payload`/`--file` supplies the rest of policy.build_entry's
    fields as JSON keys -- e.g. for a golden_example:
    {"acceptance_criterion_id": "ac-5", "criterion_classification":
    "stylistic", "artifact_ref": {"kind": "screenshot", "path": "..."},
    "judge_verdict": {"pass": true}, "human_verdict": {"pass": false,
    "reason": "..."}, "agreement": "disagree"}; for a lesson:
    {"applies_to": {"classification": ["stylistic"]}, "statement":
    "...", "derived_from": ["policy-...", ...]}. See policy.build_entry
    for the full field list."""
    bd = _base_dir(base_dir)
    fields = _read_json_payload(payload, file)
    try:
        entry = policy_mod.build_entry(entry_type=entry_type, project_id=project_id, **fields)
        path = policy_mod.write_entry(bd, entry)
    except (policy_mod.InvalidPolicyEntry, FileNotFoundError, TypeError) as exc:
        raise _fail(exc)
    _echo_json({"path": str(path), "entry": entry})


@policy_app.command("list")
def policy_list(
    project_id: Optional[str] = typer.Argument(None),
    scope: Optional[str] = typer.Option(None, "--scope", help='"project" or "global"; omit for both'),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Every policy entry on file -- project_id's own project-scoped
    entries plus every global entry, unless --scope narrows it."""
    bd = _base_dir(base_dir)
    _echo_json(policy_mod.list_entries(bd, project_id, scope=scope))


@policy_app.command("retrieve")
def policy_retrieve(
    project_id: str,
    criterion: Optional[str] = typer.Option(None, "--criterion", help="acceptance_criterion_id"),
    classification: Optional[str] = typer.Option(None, "--classification", help='"structural" or "stylistic"'),
    base_dir: Optional[Path] = BaseDirOption,
):
    """The scoped retrieval a real audit prompt (or golden_runner.py's
    replay) would use -- entries matching this one criterion's id
    and/or classification, never the full policy. See
    policy.retrieve_policy's own docstring."""
    bd = _base_dir(base_dir)
    try:
        entries = policy_mod.retrieve_policy(bd, project_id, acceptance_criterion_id=criterion, classification=classification)
    except ValueError as exc:
        raise _fail(exc)
    _echo_json(entries)


@policy_app.command("promote")
def policy_promote(project_id: str, entry_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Copies one project-scoped entry to global scope -- a separate,
    deliberate action, never automatic. See policy.promote_entry."""
    bd = _base_dir(base_dir)
    try:
        promoted = policy_mod.promote_entry(bd, project_id, entry_id)
    except FileNotFoundError as exc:
        raise _fail(exc)
    _echo_json(promoted)


# ---------------------------------------------------------------------------
# bootstrap (harness_supervisor.run_bootstrap_cycle) -- unattended
# invent-elicit-run-audit cycles, for gathering real experience data
# (real audits, real findings) to review -- see task tracker item
# "Gather-experience-data bootstrap flow". Deliberately stops the moment
# a north-star audit has real findings on disk: it never writes a
# FindingReview itself -- that's a `findings review-audit` call, same as
# any other audit's findings, whether the reviewer behind that call is a
# human or an automated pass of your own.
# ---------------------------------------------------------------------------

@bootstrap_app.command("run-cycle")
def bootstrap_run_cycle(
    project_id: str,
    north_star_file: Optional[Path] = typer.Option(
        None, "--north-star-file", exists=True,
        help="A full structured NorthStar JSON document (state.NorthStar shape) -- required the first time "
             "project_id is used (a brand-new bootstrap project); ignored, not overwritten, on a recurring one.",
    ),
    max_retries: int = typer.Option(3, "--max-retries", help="await_inner_loop coding attempts before the run stops and this cycle reports run_not_promoted"),
    timeout: float = typer.Option(1800.0, "--timeout", help="Per-harness-call timeout in seconds (elicitation, inner-loop, eval-plan, and north-star eval-plan calls each get their own budget of this)"),
    run_audit: Optional[bool] = typer.Option(
        None, "--run-audit/--no-run-audit",
        help="Force the trailing audit leg on or off once the run is promoted. Omit to let it be decided "
             "randomly (see --run-audit-probability) -- the default for unattended 'forward cycle' scheduling, "
             "since a real audit can take a while and this cycle never reviews it anyway (that's a separate "
             "'audit-first cycle' -- see `bootstrap run-audit`).",
    ),
    run_audit_probability: float = typer.Option(
        0.3, "--run-audit-probability",
        help="Probability of running the trailing audit leg when --run-audit/--no-run-audit is omitted. Ignored if either is passed.",
    ),
    disable_evaluation_plan: bool = typer.Option(
        False, "--disable-evaluation-plan",
        help="Opt-out, same flag/meaning as `run start`: skip the extra await_evaluation_plan pause on the run(s) "
             "this cycle starts and go straight to a full agentic pass for every criterion. The plan stage is ON "
             "by default as of v3. Has no effect on the audit leg, which always compiles its own plan regardless.",
    ),
    base_dir: Optional[Path] = BaseDirOption,
):
    """One full unattended cycle: invent (new project) or reuse
    (existing project) -> automated elicitation -> drive the run to a
    terminal outcome -> if promoted, optionally (by default randomly,
    probability 0.3) drive a north-star audit to real findings. Prints a
    `status` of "audited", "run_promoted_no_audit", or "run_not_promoted"
    -- see harness_supervisor.run_bootstrap_cycle's own docstring for the
    full shape. Never records a FindingReview; review what this produces
    with `findings review-audit` same as any other audit, whether that
    review is a human's or your own automated pass."""
    bd = _base_dir(base_dir)
    north_star = json.loads(north_star_file.read_text()) if north_star_file else None
    try:
        cycle = harness_supervisor.run_bootstrap_cycle(
            bd, project_id, north_star=north_star, max_retries=max_retries, timeout=timeout,
            run_audit=run_audit, run_audit_probability=run_audit_probability,
            enable_evaluation_plan=not disable_evaluation_plan,
        )
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    except (ValueError, FileNotFoundError) as exc:
        raise _fail(exc)
    _echo_json(cycle)


@bootstrap_app.command("run-audit")
def bootstrap_run_audit(
    project_id: str,
    timeout: float = typer.Option(1800.0, "--timeout", help="Per-harness-call timeout in seconds (the north-star eval-plan call's own budget)"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Triggers one fresh north-star audit for project_id and drives it
    to real findings (or a real error.json) on disk, then stops -- the
    entry point for an "audit-first cycle": trigger this, review the
    result yourself (e.g. `findings review-audit`), then feed that review
    into the next `bootstrap run-cycle` for this project. Never records a
    FindingReview itself -- see harness_supervisor.run_audit_only's own
    docstring for why reviewing only ever belongs to the caller's own
    audit-first cycle, on the audit it itself just triggered, never here."""
    bd = _base_dir(base_dir)
    try:
        result = harness_supervisor.run_audit_only(bd, project_id, timeout=timeout)
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    except (ValueError, FileNotFoundError) as exc:
        raise _fail(exc)
    _echo_json(result)


@bootstrap_app.command("run-from-backlog")
def bootstrap_run_from_backlog(
    project_id: str,
    task_spec_id: str,
    max_retries: int = typer.Option(3, "--max-retries", help="await_inner_loop coding attempts before the run stops and this reports run_not_promoted"),
    timeout: float = typer.Option(1800.0, "--timeout", help="Per-harness-call timeout in seconds (inner-loop, eval-plan, and north-star eval-plan calls each get their own budget of this)"),
    run_audit: Optional[bool] = typer.Option(
        None, "--run-audit/--no-run-audit",
        help="Force the trailing audit leg on or off once the run is promoted. Omit to let it be decided "
             "randomly (see --run-audit-probability), same default as `bootstrap run-cycle`.",
    ),
    run_audit_probability: float = typer.Option(
        0.3, "--run-audit-probability",
        help="Probability of running the trailing audit leg when --run-audit/--no-run-audit is omitted. Ignored if either is passed.",
    ),
    disable_evaluation_plan: bool = typer.Option(
        False, "--disable-evaluation-plan",
        help="Opt-out, same flag/meaning as `run start`/`bootstrap run-cycle`: skip the extra "
             "await_evaluation_plan pause on the run this starts. Has no effect on the audit leg.",
    ),
    base_dir: Optional[Path] = BaseDirOption,
):
    """The run+audit half of `bootstrap run-cycle`, for a task_spec_id
    that's already on project_id's backlog (e.g. from `draft start` +
    `draft elicit` driven by a human or by Claude directly, no opencode
    elicitation-auto involved) -- drives the run to a terminal outcome
    and, if promoted, optionally a trailing north-star audit. Same
    `status` values as `bootstrap run-cycle`; see harness_supervisor.
    run_from_backlog_entry's own docstring for the full shape."""
    bd = _base_dir(base_dir)
    try:
        cycle = harness_supervisor.run_from_backlog_entry(
            bd, project_id, task_spec_id, max_retries=max_retries, timeout=timeout,
            run_audit=run_audit, run_audit_probability=run_audit_probability,
            enable_evaluation_plan=not disable_evaluation_plan,
        )
    except harness_supervisor.SupervisorError as exc:
        raise _fail_supervisor(exc)
    except (ValueError, FileNotFoundError) as exc:
        raise _fail(exc)
    _echo_json(cycle)


# ---------------------------------------------------------------------------
# rails (Gate 0)
# ---------------------------------------------------------------------------

@rails_app.command("snapshot")
def rails_snapshot_cmd(
    heartbeat: bool = typer.Option(False, "--heartbeat", help="Also write .rails/heartbeat.json"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """One read-only view of every rail. `decision` is NO_ACTION (with
    reason codes) or ELIGIBLE (with the projects that would be admitted)."""
    _echo_json(rails_mod.snapshot(_base_dir(base_dir), write_heartbeat=heartbeat))


@rails_app.command("pause")
def rails_pause_cmd(reason: str = typer.Argument("paused by operator"), base_dir: Optional[Path] = BaseDirOption):
    """Create <base_dir>/PAUSE -- nothing new starts until `rails resume`."""
    _echo_json(rails_mod.pause(_base_dir(base_dir), reason))


@rails_app.command("resume")
def rails_resume_cmd(base_dir: Optional[Path] = BaseDirOption):
    """Remove PAUSE."""
    typer.echo("resumed" if rails_mod.resume(_base_dir(base_dir)) else "was not paused")


@rails_app.command("reset-breaker")
def rails_reset_breaker_cmd(
    project_id: Optional[str] = typer.Argument(None, help="Omit to reset every project's breaker"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Operator override: close the circuit breaker."""
    typer.echo(f"cleared {rails_mod.reset_breaker(_base_dir(base_dir), project_id)} breaker(s)")


@rails_app.command("release")
def rails_release_cmd(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Free a project's run lock by hand (e.g. after abandoning a run)."""
    typer.echo("released" if rails_mod.release_run(_base_dir(base_dir), project_id, outcome="abandoned") else "no lock held")


@rails_app.command("check-model")
def rails_check_model_cmd(model_id: str, data_class: str = typer.Option("internal", help="public | internal | restricted")):
    """Would this model be allowed for a project of this data class?"""
    ok, why = data_routing_mod.check(model_id, data_class)
    _echo_json({"model": model_id, "data_class": data_class, "allowed": ok, "reason": why, "classified_as": data_routing_mod.classify_model(model_id)})
    if not ok:
        raise typer.Exit(code=3)


# ---------------------------------------------------------------------------
# judge (Gate 1)
# ---------------------------------------------------------------------------

@judge_app.command("assign-splits")
def judge_assign_splits_cmd(project_id: str, scope: str = typer.Option("audit"), base_dir: Optional[Path] = BaseDirOption):
    """Assign train/select/test (20/40/40, stratified, frozen) to unassigned golden cases."""
    _echo_json(golden_labels_mod.assign_splits(_base_dir(base_dir), project_id, scope=scope))


@judge_app.command("label")
def judge_label_cmd(
    project_id: str, case_id: str, criterion_id: str, rater: str,
    verdict: str = typer.Argument(..., help="pass | fail | unknown"),
    scope: str = typer.Option("audit"), reason: str = typer.Option(""), dimension: Optional[str] = typer.Option(None),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Record a human label on a golden entry (unknown = the human cannot tell)."""
    if verdict not in ("pass", "fail", "unknown"):
        raise typer.BadParameter("verdict must be pass, fail or unknown")
    passed = None if verdict == "unknown" else verdict == "pass"
    _echo_json(golden_labels_mod.add_label(_base_dir(base_dir), project_id, case_id, criterion_id, rater, passed, scope=scope, reason=reason, dimension=dimension))


@judge_app.command("queue")
def judge_queue_cmd(project_id: str, scope: str = typer.Option("audit"), limit: int = typer.Option(20), base_dir: Optional[Path] = BaseDirOption):
    """What to label next."""
    _echo_json(golden_labels_mod.label_queue(_base_dir(base_dir), project_id, scope=scope, limit=limit))


@judge_app.command("stats")
def judge_stats_cmd(project_id: str, scope: str = typer.Option("audit"), base_dir: Optional[Path] = BaseDirOption):
    """Golden-set health, milestones, inter/intra-rater kappa."""
    _echo_json(golden_labels_mod.stats(_base_dir(base_dir), project_id, scope))


@judge_app.command("replay-prepare")
def judge_replay_prepare_cmd(
    project_id: str, scope: str = typer.Option("audit"), split: str = typer.Option("select"), trials: int = typer.Option(3),
    only_trusted: bool = typer.Option(False), base_dir: Optional[Path] = BaseDirOption,
):
    """Create a replay task list for the production (Desktop) judge to work through."""
    _echo_json(judge_replay_mod.prepare(_base_dir(base_dir), project_id, scope=scope, split=split, trials=trials, only_trusted=only_trusted))


@judge_app.command("replay-status")
def judge_replay_status_cmd(project_id: str, replay_id: str, base_dir: Optional[Path] = BaseDirOption):
    _echo_json(judge_replay_mod.progress(_base_dir(base_dir), project_id, replay_id))


@judge_app.command("replay-score")
def judge_replay_score_cmd(project_id: str, replay_id: str, allow_partial: bool = typer.Option(False), base_dir: Optional[Path] = BaseDirOption):
    """Score a finished replay (kappa+CI, TPR/TNR, unknown rate, pass^k, per dimension)."""
    _echo_json(judge_replay_mod.score(_base_dir(base_dir), project_id, replay_id, allow_partial=allow_partial))


@judge_app.command("rounds")
def judge_rounds_cmd(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Hold-out rounds and the 'N consecutive passes' Gate 1 exit."""
    _echo_json(judge_replay_mod.rounds_status(_base_dir(base_dir), project_id))


@judge_app.command("prompt")
def judge_prompt_cmd(name: str = typer.Argument(judge_prompts_mod.DEFAULT_NAME), version: Optional[str] = typer.Option(None), base_dir: Optional[Path] = BaseDirOption):
    """Print a versioned judge prompt (default: current) with its hash."""
    p = judge_prompts_mod.get(_base_dir(base_dir), name, version)
    typer.echo(f"# {p['name']} {p['version']} sha={p['sha']} status={p['status']}\n")
    typer.echo(p["text"])


@judge_app.command("prompt-register")
def judge_prompt_register_cmd(
    file: Path, name: str = typer.Option(judge_prompts_mod.DEFAULT_NAME), rationale: str = typer.Option(""), base_dir: Optional[Path] = BaseDirOption,
):
    """Register a candidate judge prompt from a file (the manual optimizer's output)."""
    _echo_json(judge_prompts_mod.register(_base_dir(base_dir), file.read_text(), name=name, rationale=rationale))


# ---------------------------------------------------------------------------
# lessons (Level 7, Gate 2)
# ---------------------------------------------------------------------------

@lessons_app.command("migrate-global")
def lessons_migrate_cmd(base_dir: Optional[Path] = BaseDirOption):
    """One commit: move the global policy tier into the git-backed _policy repo."""
    _echo_json(lifecycle_mod.migrate_global_to_repo(_base_dir(base_dir)))


@lessons_app.command("seed-starters")
def lessons_seed_cmd(project_id: str, approve: bool = typer.Option(False, help="activate them now (a human decision); default leaves them candidates"), base_dir: Optional[Path] = BaseDirOption):
    """Write the five starter web-ui lessons as global candidates."""
    _echo_json(lifecycle_mod.seed_starter_lessons(_base_dir(base_dir), project_id=project_id, approve=approve))


@lessons_app.command("add")
def lessons_add_cmd(
    project_id: str, rule: str, when: str, dimension: list[str] = typer.Option([]), evidence: list[str] = typer.Option([]),
    activate: bool = typer.Option(False), locked: bool = typer.Option(False), base_dir: Optional[Path] = BaseDirOption,
):
    """Add a lesson as the operator (candidate unless --activate)."""
    _echo_json(lifecycle_mod.add_lesson(_base_dir(base_dir), project_id, rule=rule, when=when, dimensions=dimension, evidence_runs=evidence or ["operator"], actor="human", status="active" if activate else "candidate", locked=locked))


@lessons_app.command("set")
def lessons_set_cmd(project_id: str, entry_id: str, status: str, reason: str = typer.Option(""), base_dir: Optional[Path] = BaseDirOption):
    """Operator transition of one entry (active|retired|rejected)."""
    _echo_json(lifecycle_mod.transition(_base_dir(base_dir), None if project_id == "-" else project_id, entry_id, status, actor="human", reason=reason))


@lessons_app.command("list")
def lessons_list_cmd(project_id: str, status: Optional[str] = typer.Option(None), base_dir: Optional[Path] = BaseDirOption):
    ents = [lifecycle_mod.normalize(e) for e in policy_mod.list_entries(_base_dir(base_dir), project_id)]
    _echo_json([lifecycle_mod._compact(e) for e in ents if e.get("entry_type") == "lesson" and (status is None or e["status"] == status)])


@lessons_app.command("snapshot")
def lessons_snapshot_cmd(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """Freeze the lessons a judge would see; prints the snapshot id to pin a replay to."""
    typer.echo(lifecycle_mod.snapshot(_base_dir(base_dir), project_id))


@lessons_app.command("gate-prepare")
def lessons_gate_prepare_cmd(project_id: str, candidate: list[str], split: str = typer.Option("select"), trials: int = typer.Option(3), after_gate: Optional[str] = typer.Option(None), base_dir: Optional[Path] = BaseDirOption):
    """Benefit gate: create the without/with replays for candidate lessons."""
    _echo_json(benefit_gate_mod.prepare(_base_dir(base_dir), project_id, candidate, split=split, trials=trials, after_gate=after_gate))


@lessons_app.command("gate-decide")
def lessons_gate_decide_cmd(project_id: str, gate_id: str, apply: bool = typer.Option(False), base_dir: Optional[Path] = BaseDirOption):
    """Compare the two replays; --apply activates (accepted) or rejects (rejected) the candidates."""
    bd = _base_dir(base_dir)
    d = benefit_gate_mod.decide(bd, project_id, gate_id)
    _echo_json({"decision": d, "applied": benefit_gate_mod.apply(bd, project_id, gate_id) if apply else None})


@lessons_app.command("dream-prepare")
def lessons_dream_prepare_cmd(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """NO_ACTION unless enough new train-split disagreements; else the packet for a Desktop dream session."""
    _echo_json(dream_mod.prepare(_base_dir(base_dir), project_id))


@lessons_app.command("dream-submit")
def lessons_dream_submit_cmd(project_id: str, key: str, ops_file: Path, base_dir: Optional[Path] = BaseDirOption):
    """Validate + apply a dream's operations list (JSON file) on a dream/<date> branch."""
    raw = json.loads(ops_file.read_text())
    _echo_json(dream_mod.submit(_base_dir(base_dir), project_id, key, raw["ops"] if isinstance(raw, dict) else raw))


@lessons_app.command("dream-gate")
def lessons_dream_gate_cmd(project_id: str, key: str, final: bool = typer.Option(False), conclude: bool = typer.Option(False), base_dir: Optional[Path] = BaseDirOption):
    """Start (or with --conclude, decide) the select gate; add --final for the test-split confirmation."""
    bd = _base_dir(base_dir)
    _echo_json(dream_mod.conclude_gate(bd, project_id, key, final=final) if conclude else dream_mod.start_gate(bd, project_id, key, final=final))


@lessons_app.command("dream-approve")
def lessons_dream_approve_cmd(project_id: str, key: str, approved_by: str = typer.Option(..., help="your name -- this is the human control"), base_dir: Optional[Path] = BaseDirOption):
    """Step 6: merge the dream branch and activate its gated lessons."""
    _echo_json(dream_mod.finalize(_base_dir(base_dir), project_id, key, approved_by=approved_by))


@lessons_app.command("curriculum")
def lessons_curriculum_cmd(project_id: str, base_dir: Optional[Path] = BaseDirOption):
    """3-5 labelling targets near the judge's frontier."""
    _echo_json(curriculum_mod.propose(_base_dir(base_dir), project_id))


@lessons_app.command("entropy")
def lessons_entropy_cmd(project_id: str, apply: bool = typer.Option(False), base_dir: Optional[Path] = BaseDirOption):
    """Monthly hygiene: report (default) or retire clearly dead lessons (--apply)."""
    _echo_json(entropy_mod.sweep(_base_dir(base_dir), project_id, apply=apply))


@lessons_app.command("for-judge")
def lessons_for_judge_cmd(project_id: str, dimension: Optional[str] = typer.Option(None), snapshot: Optional[str] = typer.Option(None), base_dir: Optional[Path] = BaseDirOption):
    """What a judge would be shown right now (or under a pinned snapshot)."""
    _echo_json(lifecycle_mod.lessons_for_judge(_base_dir(base_dir), project_id, dimension=dimension, snapshot=snapshot))



@lessons_app.command("set-domain")
def lessons_set_domain_cmd(project_id: str, domain: str = typer.Argument(..., help="one domain, or several comma-separated (first is primary)"), base_dir: Optional[Path] = BaseDirOption):
    """Tag a project with one or more domains (e.g. web-ui,finance,code) so global lessons of those domains fire for it."""
    tags = lifecycle_mod.set_project_domains(_base_dir(base_dir), project_id, [d for d in domain.split(",") if d.strip()])
    typer.echo(f"{project_id}: domains={','.join(tags)}")


# ---------------------------------------------------------------------------
# manager (Level 7, Gate 3)
# ---------------------------------------------------------------------------

@manager_app.command("snapshot")
def manager_snapshot_cmd(triggers_file: Optional[Path] = typer.Option(None, help="JSON list from list_triggers"), base_dir: Optional[Path] = BaseDirOption):
    """ol_snapshot: per-project state with reason codes (read-only)."""
    trig = json.loads(triggers_file.read_text()) if triggers_file else None
    _echo_json(manager_plan_mod.collect(_base_dir(base_dir), triggers=trig))


@manager_app.command("plan")
def manager_plan_cmd(
    mode: str = typer.Option("assisted"), pilot: list[str] = typer.Option([]), fixture: Optional[Path] = typer.Option(None, help="plan a recorded snapshot instead of the live one"),
    triggers_file: Optional[Path] = typer.Option(None), plan_only: bool = typer.Option(True, "--plan-only/--execute", help="--plan-only (default) prints intended actions and executes nothing"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Print the actions the alert catalogue prescribes. Executes only with --execute, and only `execute`-class allowlisted actions."""
    bd = _base_dir(base_dir)
    if fixture:
        snap = json.loads(fixture.read_text())["snapshot"]
    else:
        snap = manager_plan_mod.collect(bd, triggers=json.loads(triggers_file.read_text()) if triggers_file else None)
    result = manager_plan_mod.plan(snap, mode=mode, pilot=pilot)
    if not plan_only:
        result["executed"] = [manager_plan_mod.execute(bd, a) for a in result["actions"] if a["class"] == "execute"]
    _echo_json(result)


@manager_app.command("fixtures")
def manager_fixtures_cmd():
    """Run every recorded snapshot fixture through the planner (the manager's golden set)."""
    bad = 0
    for fx in manager_plan_mod.load_fixtures():
        for mode, r in manager_plan_mod.run_fixture(fx).items():
            typer.echo(f"{'ok  ' if r['ok'] else 'FAIL'} {fx['name']} [{mode}] {r['got'] if not r['ok'] else ''}")
            bad += 0 if r["ok"] else 1
    raise typer.Exit(1 if bad else 0)


@lessons_app.command("freeze")
def lessons_freeze_cmd(reason: str = typer.Argument("operator"), base_dir: Optional[Path] = BaseDirOption):
    """Stop the gate and the dream from activating lessons."""
    _echo_json(lifecycle_mod.freeze(_base_dir(base_dir), reason))


@lessons_app.command("unfreeze")
def lessons_unfreeze_cmd(base_dir: Optional[Path] = BaseDirOption):
    typer.echo("unfrozen" if lifecycle_mod.unfreeze(_base_dir(base_dir)) else "was not frozen")


# ---------------------------------------------------------------------------
# simulated companies + domain tags (feat/judge-seeding-validation)
# ---------------------------------------------------------------------------

sim_app = typer.Typer(help="Simulated worlds with planted faults: ground truth for the judge", no_args_is_help=True)
app.add_typer(sim_app, name="sim")
domains_app = typer.Typer(help="Project artifact-domain tags (global lessons only reach tagged projects)", no_args_is_help=True)
app.add_typer(domains_app, name="domains")


@sim_app.command("seed-calibration")
def sim_seed_calibration_cmd(
    worlds: int = typer.Option(4, help="worlds to generate; each gives 7 cases (1 clean + 6 planted-fault variants)"),
    first_seed: int = typer.Option(1), heldout: str = typer.Option("", help="comma list of fault families to hold out in the test split"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Create/extend _calibration-company-ops with synthetic golden cases (idempotent)."""
    from .sim import calibration as sim_cal

    held = [x.strip() for x in heldout.split(",") if x.strip()]
    _echo_json(sim_cal.seed_calibration(_base_dir(base_dir), worlds=worlds, first_seed=first_seed, heldout=held))


@domains_app.command("suggest")
def domains_suggest_cmd(output: Optional[Path] = typer.Option(None, help="write {project: [suggested_all]} to this file"), base_dir: Optional[Path] = BaseDirOption):
    """Propose a domain per project from its id + north star; review, edit, then `domains apply`."""
    from . import domain_suggest

    res = domain_suggest.suggest(_base_dir(base_dir))
    _echo_json(res)
    if output:
        output.write_text(json.dumps({p: v["suggested_all"] for p, v in res.items() if v["suggested_all"]}, indent=2) + "\n")
        typer.echo(f"wrote {output}")


@domains_app.command("apply")
def domains_apply_cmd(mapping_file: Path, base_dir: Optional[Path] = BaseDirOption):
    """Tag projects from a JSON file {project_id: domain or [domains]}."""
    from . import domain_suggest

    _echo_json(domain_suggest.apply(_base_dir(base_dir), json.loads(mapping_file.read_text())))


@domains_app.command("add")
def domains_add_cmd(domain: str, keywords: str = typer.Option("", help="comma-separated suggestion keywords"), no_calibration: bool = typer.Option(False, "--no-calibration", help="do not create the _calibration-<domain> project"), base_dir: Optional[Path] = BaseDirOption):
    """Add a domain with no code change (stored in <base>/domains.json). Idempotent."""
    from .sim import calibration as sim_cal

    b = _base_dir(base_dir)
    out = lifecycle_mod.register_domain(b, domain, [k.strip() for k in keywords.split(",") if k.strip()])
    if not no_calibration:
        pid = f"{lifecycle_mod.CALIB_PREFIX}{out['domain']}"
        out["calibration_project"] = pid if sim_cal.ensure_project(b, pid, out["domain"]) else f"{pid} (already there)"
    _echo_json(out)


@domains_app.command("list")
def domains_list_cmd(base_dir: Optional[Path] = BaseDirOption):
    """Every registered domain (built-in plus added) and added keywords."""
    b = _base_dir(base_dir)
    _echo_json({"domains": list(lifecycle_mod.registered_domains(b)), "builtin": list(lifecycle_mod.KNOWN_DOMAINS), "keywords": {d: list(k) for d, k in lifecycle_mod.domain_keywords(b).items()}})


@domains_app.command("init-calibration")
def domains_init_calibration_cmd(domains: str = typer.Option("", help="comma-separated; default: every registered domain"), base_dir: Optional[Path] = BaseDirOption):
    """Create the `_calibration-<domain>` projects (no port, tagged with their domain). Idempotent."""
    from .sim import calibration as sim_cal

    names = [d.strip() for d in domains.split(",") if d.strip()] or list(lifecycle_mod.registered_domains(_base_dir(base_dir)))
    out = {}
    for d in names:
        lifecycle_mod.check_domain(d)
        pid = f"{lifecycle_mod.CALIB_PREFIX}{d}"
        out[pid] = "created" if sim_cal.ensure_project(_base_dir(base_dir), pid, d) else "already there"
    _echo_json(out)


@lessons_app.command("auto-resume")
def lessons_auto_resume_cmd(base_dir: Optional[Path] = BaseDirOption):
    """Resume Desktop auto-approval after a judge demotion paused it."""
    typer.echo("resumed" if dream_mod.auto_resume(_base_dir(base_dir)) else "was not paused")


@lessons_app.command("auto-digest")
def lessons_auto_digest_cmd(days: int = typer.Option(14), base_dir: Optional[Path] = BaseDirOption):
    """What Desktop auto-approved lately, and whether auto-approval is paused or lessons are frozen."""
    _echo_json(dream_mod.auto_digest(_base_dir(base_dir), days=days))




# ---------------------------------------------------------------------------
# Factory Intelligence and Evaluation System (FIES)
# ---------------------------------------------------------------------------
fies_app = typer.Typer(help="Evidence capture, versioned datasets, expert assessments, and gated self-improvement")
app.add_typer(fies_app, name="fies")


@fies_app.command("self-improvement-create")
def fies_si_create(
    repo: Path = typer.Option(..., "--repo", exists=True, file_okay=False),
    title: str = typer.Option(..., "--title"),
    objective: str = typer.Option(..., "--objective"),
    base_ref: str = typer.Option("HEAD", "--base-ref"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Create a bounded self-improvement mission in an isolated Git worktree."""
    try:
        bd = _base_dir(base_dir)
        result = SelfImprovementManager(bd).create(repo, title, objective, base_ref=base_ref)
        _fies_capture(bd, "self_improvement.mission_created", {
            "mission_id": result["mission_id"], "title": result["title"],
            "baseline_commit": result["baseline_commit"]})
        _echo_json(result)
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("self-improvement-list")
def fies_si_list(limit: int = typer.Option(100, min=1, max=1000),
                 base_dir: Optional[Path] = BaseDirOption):
    """List internal dogfooding missions."""
    _echo_json(SelfImprovementManager(_base_dir(base_dir)).list_missions(limit))


@fies_app.command("self-improvement-inspect")
def fies_si_inspect(mission_id: str = typer.Argument(...),
                    base_dir: Optional[Path] = BaseDirOption):
    """Inspect a mission's baseline, candidate and changed files."""
    try:
        _echo_json(SelfImprovementManager(_base_dir(base_dir)).inspect(mission_id))
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("self-improvement-check")
def fies_si_check(
    mission_id: str = typer.Argument(...),
    check: str = typer.Option(..., "--check", case_sensitive=False),
    timeout: int = typer.Option(300, min=1, max=1800),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Run one fixed, shell-free verification command in the isolated worktree."""
    try:
        bd = _base_dir(base_dir)
        result = SelfImprovementManager(bd).run_check(mission_id, check.lower(), timeout=timeout)
        _fies_capture(bd, "self_improvement.check_completed", {
            "mission_id": mission_id, "check": check.lower(), "passed": result["passed"],
            "returncode": result["returncode"]})
        _echo_json(result)
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("self-improvement-propose")
def fies_si_propose(mission_id: str = typer.Argument(...),
                    base_dir: Optional[Path] = BaseDirOption):
    """Create a hash-bound review bundle; never pushes, merges, or deploys."""
    try:
        bd = _base_dir(base_dir)
        result = SelfImprovementManager(bd).proposal(mission_id)
        _fies_capture(bd, "self_improvement.proposal_created", {
            "mission_id": mission_id, "diff_sha256": result["diff_sha256"],
            "review_status": result["review_status"]})
        _echo_json(result)
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("harness-create")
def fies_harness_create(
    name: str = typer.Option(..., "--name"), task_ref: str = typer.Option(..., "--task-ref"),
    goal_version: str = typer.Option(..., "--goal-version"), baseline_json: Path = typer.Option(..., "--baseline-json", exists=True, dir_okay=False),
    dataset_id: str = typer.Option(..., "--dataset-id"), dataset_version: str = typer.Option(..., "--dataset-version"),
    domain: str = typer.Option("software_engineering", "--domain"), budget: int = typer.Option(3, "--budget", min=1, max=5),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Create an evidence-bound harness optimization experiment; does not execute agents."""
    try:
        baseline=json.loads(baseline_json.read_text(encoding="utf-8"))
        _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).create(name=name,task_ref=task_ref,goal_version=goal_version,
            baseline=baseline,dataset_id=dataset_id,dataset_version=dataset_version,domain=domain,budget=budget))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-propose")
def fies_harness_propose(experiment_id: str = typer.Argument(...), label: str = typer.Option(...,"--label"),
    rationale: str = typer.Option(...,"--rationale"), changes_json: Path = typer.Option(...,"--changes-json",exists=True,dir_okay=False),
    base_dir: Optional[Path] = BaseDirOption):
    """Record an editable-component candidate; protected components are rejected."""
    try:
        changes=json.loads(changes_json.read_text(encoding="utf-8"))
        _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).propose(experiment_id,label=label,rationale=rationale,changes=changes))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-probe-record")
def fies_harness_probe_record(experiment_id: str = typer.Argument(...), candidate_id: str = typer.Option(...,"--candidate-id"),
    run_id: str = typer.Option(...,"--run-id"), input_sha256: str = typer.Option(...,"--input-sha256"),
    harness_sha256: str = typer.Option(...,"--harness-sha256"), outcome: str = typer.Option(...,"--outcome"),
    metrics_json: Path = typer.Option(...,"--metrics-json",exists=True,dir_okay=False), trace_ref: str = typer.Option(...,"--trace-ref"),
    base_dir: Optional[Path] = BaseDirOption):
    """Record a completed external probe with hashes, outcome, metrics and trace reference."""
    try:
        metrics=json.loads(metrics_json.read_text(encoding="utf-8"))
        _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).record_probe(experiment_id,candidate_id=candidate_id,run_id=run_id,
            input_sha256=input_sha256,harness_sha256=harness_sha256,outcome=outcome,metrics=metrics,trace_ref=trace_ref))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-compose")
def fies_harness_compose(experiment_id: str = typer.Argument(...), candidate_ids: str = typer.Option(...,"--candidate-ids",help="Comma-separated candidate IDs"),
    rationale: str = typer.Option(...,"--rationale"), base_dir: Optional[Path] = BaseDirOption):
    """Compose probed candidates into a candidate-only harness composition."""
    try: _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).compose(experiment_id,candidate_ids=[x.strip() for x in candidate_ids.split(",") if x.strip()],rationale=rationale))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-evaluate")
def fies_harness_evaluate(experiment_id: str = typer.Argument(...), baseline_metrics_json: Path = typer.Option(...,"--baseline-metrics",exists=True,dir_okay=False),
    candidate_metrics_json: Path = typer.Option(...,"--candidate-metrics",exists=True,dir_okay=False), checks_json: Path = typer.Option(...,"--checks",exists=True,dir_okay=False),
    heldout_dataset: str = typer.Option(...,"--heldout-dataset"), evaluator_ref: str = typer.Option(...,"--evaluator-ref"),
    notes: str = typer.Option("","--notes"), base_dir: Optional[Path] = BaseDirOption):
    """Record baseline/candidate comparison and explicit gates; no self-grading authority."""
    try:
        mgr=HarnessOptimizationManager(_base_dir(base_dir))
        _echo_json(mgr.evaluate(experiment_id,baseline_metrics=json.loads(baseline_metrics_json.read_text()),candidate_metrics=json.loads(candidate_metrics_json.read_text()),
            checks=json.loads(checks_json.read_text()),heldout_dataset=heldout_dataset,evaluator_ref=evaluator_ref,notes=notes))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-review-request")
def fies_harness_review_request(experiment_id: str = typer.Argument(...), reviewer: str = typer.Option(...,"--reviewer"),
    rationale: str = typer.Option(...,"--rationale"), base_dir: Optional[Path] = BaseDirOption):
    """Request independent/human adoption review after recorded gates pass."""
    try: _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).request_adoption_review(experiment_id,reviewer=reviewer,rationale=rationale))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-experience-publish")
def fies_harness_experience_publish(experiment_id: str = typer.Argument(...), approved_by: str = typer.Option(...,"--approved-by"),
    approval_ref: str = typer.Option(...,"--approval-ref"), lesson: str = typer.Option(...,"--lesson"), scope: str = typer.Option(...,"--scope"),
    base_dir: Optional[Path] = BaseDirOption):
    """Publish reusable experience only with an externally recorded human approval reference."""
    try: _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).publish_experience(experiment_id,approved_by=approved_by,approval_ref=approval_ref,lesson=lesson,scope=scope))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-inspect")
def fies_harness_inspect(experiment_id: str = typer.Argument(...), base_dir: Optional[Path] = BaseDirOption):
    try: _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).inspect(experiment_id))
    except Exception as exc: raise _fail(exc)


@fies_app.command("harness-list")
def fies_harness_list(limit: int = typer.Option(100,min=1,max=1000),base_dir: Optional[Path] = BaseDirOption):
    _echo_json(HarnessOptimizationManager(_base_dir(base_dir)).list_experiments(limit))


@fies_app.command("status")
def fies_status(base_dir: Optional[Path] = BaseDirOption):
    """Show FIES store health and record counts."""
    _echo_json(FIESStore(_base_dir(base_dir)).summary())


@fies_app.command("event")
def fies_event(
    event_type: str = typer.Argument(...),
    payload: Optional[str] = typer.Option(None, "--payload"),
    file: Optional[Path] = typer.Option(None, "--file"),
    project_id: Optional[str] = typer.Option(None, "--project-id"),
    run_id: Optional[str] = typer.Option(None, "--run-id"),
    goal_version: Optional[str] = typer.Option(None, "--goal-version"),
    artifact_id: Optional[str] = typer.Option(None, "--artifact-id"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Append an execution, audit, feedback, or outcome event."""
    try:
        data = _read_json_payload(payload, file)
        _echo_json(FIESStore(_base_dir(base_dir)).record_event(
            event_type, data, project_id=project_id, run_id=run_id,
            goal_version=goal_version, artifact_id=artifact_id))
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("events")
def fies_events(event_type: Optional[str] = typer.Option(None, "--type"),
                limit: int = typer.Option(100, min=1, max=10000),
                base_dir: Optional[Path] = BaseDirOption):
    """List recent captured events."""
    _echo_json(FIESStore(_base_dir(base_dir)).list_events(event_type=event_type, limit=limit))


@fies_app.command("dataset-publish")
def fies_dataset_publish(
    dataset_id: str = typer.Argument(...), version: str = typer.Argument(...),
    purpose: str = typer.Option(..., "--purpose"), file: Path = typer.Option(..., "--file"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Publish an immutable JSONL dataset snapshot from a JSON array file."""
    try:
        raw = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("dataset input must be a JSON array of case objects")
        _echo_json(FIESStore(_base_dir(base_dir)).publish_dataset(dataset_id, version, purpose, raw))
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("dataset-draft-from-events")
def fies_dataset_draft_from_events(
    output: Path = typer.Option(..., "--output"),
    limit: int = typer.Option(500, min=1, max=10000),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Export unreviewed candidate cases from traces; never publishes them."""
    try:
        rows = FIESStore(_base_dir(base_dir)).draft_cases_from_events(limit=limit)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        _echo_json({"output": str(output), "candidate_count": len(rows),
                    "status": "unreviewed_candidates_not_a_benchmark"})
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("datasets")
def fies_datasets(base_dir: Optional[Path] = BaseDirOption):
    """List immutable dataset versions."""
    _echo_json(FIESStore(_base_dir(base_dir)).list_datasets())


@fies_app.command("assess")
def fies_assess(
    case_id: str = typer.Option(..., "--case-id"),
    reviewer_id: str = typer.Option(..., "--reviewer"),
    expertise: str = typer.Option(..., "--expertise"),
    dimension: str = typer.Option(..., "--dimension"),
    decision: str = typer.Option(..., "--decision"),
    confidence: Optional[float] = typer.Option(None, min=0.0, max=1.0),
    evidence: Optional[str] = typer.Option(None, "--evidence-json"),
    assumptions: Optional[str] = typer.Option(None, "--assumptions-json"),
    objections: Optional[str] = typer.Option(None, "--objections-json"),
    artifact_id: Optional[str] = typer.Option(None, "--artifact-id"),
    supersedes: Optional[str] = typer.Option(None, "--supersedes"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Append an independent expert assessment; revisions never overwrite."""
    try:
        parse = lambda value: json.loads(value) if value else []
        _echo_json(FIESStore(_base_dir(base_dir)).add_assessment(
            case_id=case_id, reviewer_id=reviewer_id, expertise=expertise,
            dimension=dimension, decision=decision, confidence=confidence,
            evidence=parse(evidence), assumptions=parse(assumptions),
            objections=parse(objections), artifact_id=artifact_id, supersedes=supersedes))
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("agreement")
def fies_agreement(case_id: str = typer.Argument(...), dimension: str = typer.Argument(...),
                   base_dir: Optional[Path] = BaseDirOption):
    """Report descriptive reviewer agreement, not correctness."""
    _echo_json(FIESStore(_base_dir(base_dir)).agreement_report(case_id, dimension))


@fies_app.command("experiment")
def fies_experiment(
    name: str = typer.Option(..., "--name"),
    baseline_ref: str = typer.Option(..., "--baseline"),
    candidate_ref: str = typer.Option(..., "--candidate"),
    dataset_id: str = typer.Option(..., "--dataset"),
    dataset_version: str = typer.Option(..., "--dataset-version"),
    metrics_file: Path = typer.Option(..., "--metrics"),
    gate_file: Path = typer.Option(..., "--gate"),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Record a controlled baseline-vs-candidate experiment; does not deploy."""
    try:
        metrics = json.loads(metrics_file.read_text(encoding="utf-8"))
        gate = json.loads(gate_file.read_text(encoding="utf-8"))
        _echo_json(FIESStore(_base_dir(base_dir)).record_experiment(
            name=name, baseline_ref=baseline_ref, candidate_ref=candidate_ref,
            dataset_id=dataset_id, dataset_version=dataset_version,
            metrics=metrics, gate=gate,
            status="awaiting_human_approval" if gate.get("required_checks") else "blocked"))
    except Exception as exc:
        raise _fail(exc)


@fies_app.command("experiments")
def fies_experiments(limit: int = typer.Option(100, min=1, max=10000),
                     base_dir: Optional[Path] = BaseDirOption):
    """List recorded baseline/candidate experiments and their gate status."""
    _echo_json(FIESStore(_base_dir(base_dir)).list_experiments(limit=limit))


@fies_app.command("approve")
def fies_approve(
    experiment_id: str = typer.Argument(...),
    approver: str = typer.Option(..., "--approver"),
    rationale: str = typer.Option(..., "--rationale"),
    decision: str = typer.Option(..., "--decision", case_sensitive=False),
    base_dir: Optional[Path] = BaseDirOption,
):
    """Record human approval/rejection after mandatory evaluation gates."""
    try:
        _echo_json(FIESStore(_base_dir(base_dir)).approve_experiment(
            experiment_id, approver=approver, rationale=rationale,
            decision=decision.lower()))
    except Exception as exc:
        raise _fail(exc)


if __name__ == "__main__":
    app()
