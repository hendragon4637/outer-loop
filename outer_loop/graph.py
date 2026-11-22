"""
Assembles the outer-loop StateGraph and exposes the entrypoints an
orchestrator (or a CLI, or a scenario harness) actually calls:

    init_project(...)         -- one-time: workspace/<id>/ git init + seed commit
    start_run(...)             -- given an already-drafted backlog entry's
                                   task_spec_id, cuts a run worktree and
                                   runs the deterministic prepare_run step,
                                   pausing at await_inner_loop
    resume_run(...)            -- the operator's manual "the harness is done"
                                   call; always requires an explicit
                                   ArtifactSubmission-shaped dict, never fires
                                   on its own (no timeout, ever)
    resume_evaluation_plan(...) -- the operator's manual "the plan is
                                   compiled" call, at await_evaluation_plan
                                   (opt-in -- see start_run(enable_evaluation_
                                   plan=...)). Its own validation model
                                   (EvaluationPlan, not ArtifactSubmission),
                                   so it gets its own function rather than
                                   overloading resume_run.

North star and elicitation don't live in this graph at all anymore --
see backlog_graph.py. That's a separate, smaller graph that runs entirely
before any worktree exists, producing a project's north star (once) and
a pool of immutable, run-ready BacklogEntry records. A human selects one
of those (by task_spec_id) when calling start_run here; this graph's own
job starts from there. The *only* thing that still calls an LLM
automatically, anywhere in either graph, is translate_spec_delta -- the
same-run retry path, deliberately left alone. No `artifact_interface`
callable either way -- evaluation reaches the artifact through the
Makefile/AGENTS.md contract inside the worktree itself (via promptfoo),
not through a Python function the outer loop's own process has to hold a
reference to.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Callable, Optional

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import ValidationError

from . import git_ops, nodes, observability, rails
from . import playbook_activation, runtime_guardrails
from .state import ArtifactSubmission, BacklogEntry, EvaluationPlan, OuterLoopState

try:
    from langfuse.langchain import CallbackHandler as LangfuseCallbackHandler
except ImportError:  # Langfuse is optional at import time, required at runtime
    LangfuseCallbackHandler = None  # type: ignore


def build_checkpointer(db_path: str = "outer_loop_checkpoints.db") -> SqliteSaver:
    """Built from a raw, long-lived sqlite3.Connection rather than
    SqliteSaver.from_conn_string(...) (a context manager meant for short
    `with` blocks) -- this needs to stay open across start_run/resume_run
    calls that may be minutes, hours, or days apart. Swap for
    PostgresSaver behind this same function for concurrent projects.

    check_same_thread=False only disables sqlite3's same-thread
    assertion -- it says nothing about concurrency. Confirmed as a real
    gap once this connection started getting hit from several of this
    process's own worker threads at once (one per concurrent MCP tool
    call, see mcp_server.py's `@_tool()` thread-offload): the default
    rollback-journal mode blocks every reader for the duration of any
    writer's transaction, and the default busy_timeout (0) means a
    second thread that loses that race gets an immediate "database is
    locked" OperationalError instead of waiting. See
    _apply_sqlite_concurrency_pragmas below -- shared by this module's,
    backlog_graph's, and northstar_graph's checkpointer builders so all
    three sqlite files get the same treatment."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    _apply_sqlite_concurrency_pragmas(conn)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()
    return checkpointer


def _apply_sqlite_concurrency_pragmas(conn: sqlite3.Connection) -> None:
    """WAL mode lets readers proceed without blocking on an in-progress
    writer (the default rollback-journal mode blocks every reader for
    the writer's whole transaction) -- the main fix for concurrent
    access from several worker threads at once. busy_timeout makes a
    thread that still loses a write-write race wait and retry for that
    many milliseconds instead of raising "database is locked"
    immediately (the sqlite3 default is 0, i.e. no wait at all).
    OUTER_LOOP_SQLITE_BUSY_TIMEOUT_MS overrides the wait; see
    .env.example. Safe to call on every connection open, including an
    existing db file already in this mode -- busy_timeout/synchronous
    are per-connection settings with no persisted state to re-apply,
    and journal_mode=WAL is itself idempotent (re-setting it on an
    already-WAL file is a cheap no-op) -- neither touches a single row
    of existing data. scripts/migrate_sqlite_wal.py
    does the same thing standalone, with a backup + integrity check, for
    switching an existing deployment's db files over without starting
    the server."""
    busy_timeout_ms = int(os.environ.get("OUTER_LOOP_SQLITE_BUSY_TIMEOUT_MS", "30000"))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")


def build_graph(checkpointer):
    graph = StateGraph(OuterLoopState)

    graph.add_node("prepare_run", nodes.prepare_run)
    graph.add_node("await_inner_loop", nodes.await_inner_loop)
    graph.add_node("check_precondition", nodes.check_precondition)
    graph.add_node("await_evaluation_plan", nodes.await_evaluation_plan)
    graph.add_node("await_external_review", nodes.await_external_review)
    graph.add_node("evaluate", nodes.evaluate)
    graph.add_node("translate_spec_delta", nodes.translate_spec_delta)
    graph.add_node("promote", nodes.promote)
    graph.add_node("escalate", nodes.escalate)

    # Fixed edges, not conditional: prepare_run is deterministic (no
    # interrupt, nothing left to branch on -- the backlog entry it reads
    # was already validated back when it was drafted, see
    # backlog_graph.supply_elicitation).
    graph.add_edge(START, "prepare_run")
    graph.add_edge("prepare_run", "await_inner_loop")
    graph.add_conditional_edges(
        "await_inner_loop",
        nodes.route_after_inner_loop,
        {"check_precondition": "check_precondition"},
    )
    # await_evaluation_plan is on by default (state["evaluation_plan_enabled"],
    # set once at start_run(...)) -- route_after_
    # precondition only skips it when that flag is off, so callers that
    # pass enable_evaluation_plan=False get precondition passing straight
    # to evaluate, same as before this node existed.
    graph.add_conditional_edges(
        "check_precondition",
        nodes.route_after_precondition,
        {
            "await_evaluation_plan": "await_evaluation_plan",
            "await_external_review": "await_external_review",
            "evaluate": "evaluate",
            "translate_spec_delta": "translate_spec_delta",
            "escalate": "escalate",
        },
    )
    graph.add_edge("await_evaluation_plan", "evaluate")
    graph.add_edge("await_external_review", "evaluate")
    graph.add_conditional_edges(
        "evaluate",
        nodes.route_after_evaluation,
        {
            "promote": "promote",
            "translate_spec_delta": "translate_spec_delta",
            "escalate": "escalate",
        },
    )
    graph.add_conditional_edges(
        "translate_spec_delta",
        nodes.route_after_translation,
        {"await_inner_loop": "await_inner_loop", "escalate": "escalate"},
    )
    graph.add_edge("promote", END)
    graph.add_edge("escalate", END)

    return graph.compile(checkpointer=checkpointer)


def build_langfuse_handler() -> Optional["LangfuseCallbackHandler"]:
    if LangfuseCallbackHandler is None:
        return None
    if not os.environ.get("LANGFUSE_PUBLIC_KEY"):
        return None
    return LangfuseCallbackHandler()


def _base_config(
    *,
    thread_id: str,
    project_id: str,
    base_dir: Path,
    tags: list[str],
    llm_provider: Optional[str] = None,
    llm_model: Optional[str] = None,
    evaluation_runner: Optional[Callable] = None,
) -> dict[str, Any]:
    handler = build_langfuse_handler()
    callbacks = [handler] if handler else []
    configurable: dict[str, Any] = {
        "thread_id": thread_id,
        "base_dir": str(base_dir),
        "langfuse_callbacks": callbacks,
    }
    if llm_provider:
        configurable["llm_provider"] = llm_provider
    if llm_model:
        configurable["llm_model"] = llm_model
    if evaluation_runner is not None:
        configurable["evaluation_runner"] = evaluation_runner
    return {
        "configurable": configurable,
        "callbacks": callbacks,
        "metadata": {
            "project_id": project_id,
            "llm_provider": llm_provider or "default",
            # First-class Langfuse attrs (read by CallbackHandler at the
            # root run only): Users tab groups by project, Sessions tab
            # groups by run. thread_id is already "{project}/run-{N}".
            "langfuse_user_id": project_id,
            "langfuse_session_id": thread_id,
            # Deterministic trace id so scores can be posted before/without
            # a trace lookup (see observability.run_trace_id).
            "outer_loop_trace_id": observability.run_trace_id(thread_id),
        },
        "tags": tags,
    }


def init_project(base_dir: Path, project_id: str) -> Path:
    """One-time per project. Fails outright (git_ops.ProjectAlreadyExists)
    if project_id is already taken -- no auto-uniquification."""
    return git_ops.init_project(base_dir, project_id)


def start_run(
    graph,
    *,
    project_id: str,
    run_number: int,
    base_dir: Path,
    task_spec_id: str,
    llm_provider: Optional[str] = None,
    llm_model: Optional[str] = None,
    evaluation_runner: Optional[Callable] = None,
    enable_evaluation_plan: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Cuts worktrees/<project_id>/run-<run_number>/ off current master
    and runs it through the deterministic prepare_run step, pausing at
    await_inner_loop. `task_spec_id` selects which already-drafted
    BacklogEntry (see backlog_graph.py) this run is for -- north star,
    personas, and elicitation happened earlier and elsewhere, not here.
    Raises FileNotFoundError if that backlog entry doesn't exist.

    llm_provider/llm_model/evaluation_runner are still relevant here even
    though nothing in this call itself makes an LLM call: translate_spec_
    delta (the automated same-run retry path) and evaluate still do.

    enable_evaluation_plan is on by default: leave it True to
    have this run pause once more, at await_evaluation_plan, right after
    check_precondition passes and before evaluate -- see
    nodes.await_evaluation_plan and resume_evaluation_plan below. Pass
    False (CLI: --disable-evaluation-plan) to opt out. Fixed
    for the life of the run once set here; there's no mid-run toggle."""
    workspace_path = base_dir / "workspace" / project_id
    backlog_path = workspace_path / git_ops.OUTER_LOOP_DIR / "backlog" / f"{task_spec_id}.json"
    if not backlog_path.exists():
        raise FileNotFoundError(
            f"no backlog entry '{task_spec_id}' for project {project_id!r} at {backlog_path} "
            f"-- draft one first via backlog_graph.start_backlog_draft(...)"
        )
    # Human-guided activation is checked BEFORE run admission or worktree creation.
    # Default off preserves the sealed benchmark and historical run behavior.
    playbook_activation.require(base_dir, project_id, task_spec_id)
    try:
        backlog_entry = BacklogEntry(**json.loads(backlog_path.read_text()))
    except (ValidationError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"backlog entry {task_spec_id!r} on disk does not match BacklogEntry: {exc}") from exc

    # Gate 0 rails: PAUSE, one-active-run lock, WIP cap, circuit breaker,
    # dedup and daily budget -- checked and taken atomically, before any
    # worktree exists. Raises rails.RailsRefusal (carries a stable .code).
    # OUTER_LOOP_RAILS_DISABLED=1 bypasses (tests / one-off recovery only).
    from .autonomous_preflight_v1 import require_ready_for_admission
    require_ready_for_admission()  # before rails lock/breaker; typed INFRA_PRECHECK, flag-gated
    rails_taken = False
    if os.environ.get("OUTER_LOOP_RAILS_DISABLED") != "1":
        rails.admit_run_start(base_dir, project_id, run_number)
        rails_taken = True
    try:
        worktree_path, run_branch = git_ops.create_run(base_dir, project_id, run_number)
    except Exception:
        if rails_taken:
            rails.release_run(base_dir, project_id, outcome="abandoned", run_number=run_number)
        raise

    thread_id = f"{project_id}/run-{run_number}"
    config = _base_config(
        thread_id=thread_id,
        project_id=project_id,
        base_dir=base_dir,
        tags=["outer-loop", "run"],
        llm_provider=llm_provider,
        llm_model=llm_model,
        evaluation_runner=evaluation_runner,
    )
    initial_state: dict[str, Any] = {
        "project_id": project_id,
        "run_number": run_number,
        "run_branch": run_branch,
        "workspace_path": str(workspace_path),
        "worktree_path": str(worktree_path),
        "backlog_entry": backlog_entry.model_dump(),
        "evaluation_plan_enabled": enable_evaluation_plan,
        "runtime_guard_mode": runtime_guardrails.mode(),
    }
    result = graph.invoke(initial_state, config=config)
    return result, config


def _touch_run_lock(config: dict[str, Any]) -> None:
    """Keep a run's lock alive while a human drives it step by step.
    thread_id is "<project_id>/run-<N>"."""
    cfg = config.get("configurable") or {}
    thread_id, base_dir = cfg.get("thread_id", ""), cfg.get("base_dir")
    if base_dir and "/run-" in thread_id:
        try:
            rails.touch_run(Path(base_dir), thread_id.rsplit("/run-", 1)[0])
        except OSError:
            pass


def resume_run(graph, config: dict[str, Any], submission: dict[str, Any]) -> dict[str, Any]:
    """The operator's manual "the harness is done" call -- always
    explicit, always requires a real submission dict. Resumes
    await_inner_loop specifically; calling this while the run is paused
    at await_evaluation_plan instead just fails the ArtifactSubmission
    validation below, since that stage's resume value is shaped
    completely differently -- see resume_evaluation_plan.

    Validated against ArtifactSubmission before it ever reaches the
    graph: this is an operator/caller mistake, not an agentic failure, so
    it fails fast and synchronously here rather than surfacing confusedly
    three nodes later."""
    try:
        validated = ArtifactSubmission(**submission)
    except ValidationError as exc:
        raise ValueError(f"submission does not match ArtifactSubmission: {exc}") from exc
    from .runtime_guardrails import mode, validate_builder_submission, require_pinned_mode
    snapshot = graph.get_state(config)
    require_pinned_mode(snapshot.values.get("runtime_guard_mode"))
    if mode() == "strict":
        if snapshot.next != ("await_inner_loop",):
            raise ValueError("run is not waiting for the builder")
        state = snapshot.values
        errors = validate_builder_submission(
            validated.model_dump(),
            expected_commit=git_ops.get_commit_sha(Path(state["worktree_path"])),
        )
        if errors:
            raise ValueError("strict builder submission rejected: " + "; ".join(errors))
    _touch_run_lock(config)
    return graph.invoke(Command(resume=validated.model_dump()), config=config)


def resume_evaluation_plan(graph, config: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """The operator's manual "the plan is compiled" call, at
    await_evaluation_plan (opt-in -- see start_run(enable_evaluation_
    plan=...)). Deliberately a separate function from resume_run rather
    than a generalized one: this is a second, differently-shaped
    interrupt, so it gets its own validation model (EvaluationPlan, not
    ArtifactSubmission) instead of resume_run trying to guess which shape
    a given pause expects. Same fail-fast-and-synchronous rule as
    resume_run applies here too."""
    try:
        validated = EvaluationPlan(**plan)
    except ValidationError as exc:
        raise ValueError(f"plan does not match EvaluationPlan: {exc}") from exc
    from .runtime_guardrails import require_pinned_mode
    require_pinned_mode(graph.get_state(config).values.get("runtime_guard_mode"))
    _touch_run_lock(config)
    return graph.invoke(Command(resume=validated.model_dump()), config=config)


def resume_external_review(graph, config: dict[str, Any], receipt: dict[str, Any],
                           authenticated_client: Optional[str] = None) -> dict[str, Any]:
    """Validate an approved-client review receipt before resuming a strict run.

    A distinct session and evidence references are required. The MCP identity
    and evidence refs still require independent authentication at the tool
    boundary. No false claim of cryptographic reviewer independence.

    Keys starting with "_" are reserved for server-bound provenance and are rejected
    in caller input; the authenticated reviewer id can only arrive through the
    ``authenticated_client`` parameter.
    """
    if any(isinstance(k, str) and k.startswith("_") for k in receipt):
        raise ValueError("receipt contains reserved keys")
    from .runtime_guardrails import mode, validate_external_review
    if mode() != "strict":
        raise ValueError("external review requires strict runtime mode")
    snapshot = graph.get_state(config)
    from .runtime_guardrails import require_pinned_mode
    require_pinned_mode(snapshot.values.get("runtime_guard_mode"))
    if snapshot.next != ("await_external_review",):
        raise ValueError("run is not waiting for an external review")
    state = snapshot.values
    submitted = state.get("submission") or {}
    errors = validate_external_review(
        receipt,
        expected_commit=submitted.get("commit_sha", ""),
        criteria=state["task_spec"]["acceptance_criteria"],
        builder_actor=submitted.get("builder_session_id") or submitted.get("harness_used", ""),
    )
    if errors:
        raise ValueError("external review rejected: " + "; ".join(errors))
    _touch_run_lock(config)
    bound = dict(receipt)
    if authenticated_client:
        bound["_authenticated_reviewer_client_id"] = authenticated_client
    return graph.invoke(Command(resume=bound), config=config)


def is_paused(result: dict[str, Any]) -> bool:
    return bool(result.get("__interrupt__"))


def pending_interrupt(result: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The raw payload of whichever interrupt() this run is currently
    paused at, or None if it isn't paused. Both await_inner_loop and
    await_evaluation_plan tag their payload with a "stage" key
    specifically so a caller can tell them apart without guessing from
    shape alone -- see status.py for the one place that actually branches
    on it."""
    interrupts = result.get("__interrupt__") or []
    if not interrupts:
        return None
    return interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]


def pending_task_spec(result: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The task_spec a paused run is sitting on, regardless of which
    interrupt it's paused at -- await_inner_loop and (opt-in)
    await_evaluation_plan both carry it in their payload, so this stays a
    safe convenience accessor either way. Use pending_interrupt(...)
    directly (and its "stage" key) when it actually matters which
    interrupt this is."""
    payload = pending_interrupt(result)
    return payload.get("task_spec") if payload else None
