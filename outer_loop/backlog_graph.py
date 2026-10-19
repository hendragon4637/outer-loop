"""
Assembles the backlog-drafting StateGraph and exposes its entrypoints.
Separate from the per-run graph in graph.py: this graph runs entirely
before any worktree exists, and graph.py's per-run graph now starts from
an already-selected backlog entry -- it never touches await_north_star or
await_elicitation itself.

    start_backlog_draft(...)   -- begins a drafting session for a
                                   project; pauses at await_north_star on
                                   a project's first-ever session, or
                                   straight at await_elicitation once a
                                   north star already exists
    supply_north_star(...)     -- the human's "here's the vision" call;
                                   created once, never updated afterward
    supply_elicitation(...)    -- the human's "here's the persona
                                   additions + task spec" call; produces
                                   exactly one new, immutable backlog entry
    list_backlog(...)          -- read-only: every backlog entry on file
                                   for a project, newest first

Concurrent drafting sessions for the same project are fine -- each
start_backlog_draft(...) call gets its own thread_id, so there's no
locking here, unlike start_run's one-active-run-per-project guard (rails.admit_run_start, added in Gate 0; before that this comment described a guard that did not exist) (which
still applies only to actual worktrees/runs, not to drafting).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import ValidationError

from . import backlog_nodes as nodes, rails
from . import git_ops
from . import graph as graph_mod
from .state import BacklogDraftState, ElicitationOutput, NorthStar, Observation, Persona


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_backlog_checkpointer(db_path: str = "outer_loop_backlog_checkpoints.db") -> SqliteSaver:
    """Same rationale as graph.build_checkpointer -- a raw, long-lived
    connection, not the from_conn_string(...) context-manager form. Fine
    to point this at the same db file as the per-run graph's checkpointer
    (different thread_id namespaces keep them apart); a separate file is
    just as fine if you'd rather keep them physically split.

    Shares graph._apply_sqlite_concurrency_pragmas with the other two
    checkpointer builders (see that function's docstring) -- the module
    docstring above's "no locking here, concurrent drafting sessions are
    fine" is about not needing a Python-level lock around invoke() calls
    (still true, left alone), which is a different question from this
    connection's own WAL/busy_timeout settings under concurrent access."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    graph_mod._apply_sqlite_concurrency_pragmas(conn)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()
    return checkpointer


def build_backlog_graph(checkpointer):
    graph = StateGraph(BacklogDraftState)

    graph.add_node("await_north_star", nodes.await_north_star)
    graph.add_node("await_elicitation", nodes.await_elicitation)

    graph.add_conditional_edges(
        START,
        nodes.route_entry,
        {"await_north_star": "await_north_star", "await_elicitation": "await_elicitation"},
    )
    graph.add_edge("await_north_star", "await_elicitation")
    graph.add_edge("await_elicitation", END)

    return graph.compile(checkpointer=checkpointer)


def start_backlog_draft(graph, *, project_id: str, base_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Begins a drafting session. Loads whatever the project already has
    on file (north_star.json, personas.json) so route_entry can skip
    await_north_star when it's not needed -- this is a read of
    workspace/<project_id>/.outer_loop/, not anything held in memory from
    a previous session, so it's correct even against a project other
    sessions have already drafted into."""
    base_dir = Path(base_dir)
    rails.require_not_paused(base_dir, "a backlog draft")
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id} (call outer_loop.init_project first)")

    north_star_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/north_star.json")
    personas_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/personas.json")

    thread_id = f"{project_id}/backlog-draft-{uuid4().hex[:8]}"
    config: dict[str, Any] = {
        "configurable": {"thread_id": thread_id, "base_dir": str(base_dir)},
        "metadata": {"project_id": project_id},
        "tags": ["outer-loop", "backlog-draft"],
    }
    initial_state: dict[str, Any] = {
        "project_id": project_id,
        "workspace_path": str(workspace_path),
        "north_star": json.loads(north_star_raw)["north_star"] if north_star_raw else None,
        "persona_pool": json.loads(personas_raw) if personas_raw else [],
    }
    result = graph.invoke(initial_state, config=config)
    return result, config


def supply_north_star(graph, config: dict[str, Any], *, north_star: str) -> dict[str, Any]:
    """Validated synchronously, before the graph ever sees it -- same
    pattern as every other manual handoff in this package (a malformed
    call is a caller mistake, not an agentic failure)."""
    if not north_star or not north_star.strip():
        raise ValueError("north_star must be a non-empty string")
    return graph.invoke(Command(resume={"north_star": north_star}), config=config)


def update_north_star(base_dir: Path, project_id: str, north_star: dict[str, Any]) -> dict[str, Any]:
    """Directly overwrites a project's north_star.json -- no interrupt,
    no graph involved at all, same shape of operation as log_observation
    (validate, write, commit, done). Exists because v3 restructures
    north_star from a plain string into a real NorthStar shape (see
    state.NorthStar), and an already-running project's existing
    north_star.json needs a way to move onto that shape. Deliberately
    NOT routed through await_north_star's interrupt/resume machinery --
    that exists for a project's first-ever draft (see backlog_nodes.
    route_entry), not for this; going through it would mean relaxing its "skip if one already exists" gate for no real
    benefit, since nothing about this operation needs a pause-and-resume
    at all.

    Validated against state.NorthStar before ever touching disk, same
    fail-fast-and-synchronous rule as every other manual handoff in this
    package. No versioning, no diff against what's currently on file --
    a deliberate overwrite, on purpose; the one thing preserved from the
    existing file is created_at, so repeated edits don't lose the
    project's original north-star date."""
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    try:
        validated = NorthStar(**north_star)
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"north_star does not match the structured NorthStar shape: {exc}") from exc

    existing_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/north_star.json")
    created_at = None
    if existing_raw:
        try:
            created_at = json.loads(existing_raw).get("created_at")
        except json.JSONDecodeError:
            created_at = None

    payload = {
        "north_star": validated.model_dump(),
        "created_at": created_at or _now(),
        "updated_at": _now(),
    }
    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {"north_star.json": git_ops.dump_json(payload)},
        message="outer-loop: north star (edited)",
    )
    return validated.model_dump()


def supply_elicitation(
    graph,
    config: dict[str, Any],
    *,
    new_personas: Optional[list[dict[str, Any]]] = None,
    task_spec_draft: dict[str, Any],
) -> dict[str, Any]:
    """Validated synchronously, before the graph ever sees it. Rejects a
    task_spec_draft with no 'structural' acceptance criterion outright --
    an all-stylistic backlog entry would just escalate the moment a run
    tried to use it (see nodes.translate_spec_delta's equivalent check),
    so there's no reason to let one into the backlog in the first place."""
    new_personas = new_personas or []
    try:
        validated_personas = [Persona(**p) for p in new_personas]
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"new_personas do not match Persona: {exc}") from exc
    try:
        validated_output = ElicitationOutput(**task_spec_draft)
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"task_spec_draft does not match ElicitationOutput: {exc}") from exc
    if not any(c.classification == "structural" for c in validated_output.acceptance_criteria):
        raise ValueError("task_spec_draft needs at least one 'structural' acceptance criterion")

    resume_payload = {
        "new_personas": [p.model_dump() for p in validated_personas],
        "task_spec_draft": validated_output.model_dump(),
    }
    return graph.invoke(Command(resume=resume_payload), config=config)


def list_backlog(base_dir: Path, project_id: str) -> list[dict[str, Any]]:
    """Read-only: every backlog entry on file for a project, newest
    first. Plain filesystem read against workspace/<project_id>/
    .outer_loop/backlog/ -- no graph/checkpointer involved, since a
    backlog entry's git commit (from await_elicitation) is already its
    durable record."""
    backlog_dir = Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / "backlog"
    if not backlog_dir.exists():
        return []
    entries = [json.loads(p.read_text()) for p in backlog_dir.glob("*.json")]
    return sorted(entries, key=lambda e: e.get("created_at", ""), reverse=True)


def log_observation(
    base_dir: Path,
    project_id: str,
    *,
    summary: str,
    run_id: Optional[str] = None,
    evidence: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Records one piece of real-world signal about a promoted run --
    something a human noticed in production -- for later use in an
    observation-feedback drafting session (see
    outer_loop_observation_feedback_system_prompt.md). Append-only, same
    shape of operation as a backlog entry: not a graph node, because
    logging a plain fact isn't a workflow step with a "next action" a
    router needs to branch on -- it's a git-backed record, nothing more."""
    if not summary or not summary.strip():
        raise ValueError("summary must be a non-empty string")
    workspace_path = Path(base_dir) / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")

    observation_id = f"{project_id}-obs-{uuid4().hex[:8]}"
    try:
        observation = Observation(
            observation_id=observation_id,
            run_id=run_id,
            summary=summary,
            evidence=evidence or {},
            logged_at=_now(),
        )
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"observation does not match Observation: {exc}") from exc

    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {f"observations/{observation_id}.json": git_ops.dump_json(observation.model_dump())},
        message=f"outer-loop: observation {observation_id}",
    )
    return observation.model_dump()


def list_observations(base_dir: Path, project_id: str) -> list[dict[str, Any]]:
    """Read-only: every observation on file for a project, newest first --
    same pattern as list_backlog. Nothing to invoke here either; an
    observation's git commit (from log_observation) is already its
    durable record."""
    obs_dir = Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / "observations"
    if not obs_dir.exists():
        return []
    entries = [json.loads(p.read_text()) for p in obs_dir.glob("*.json")]
    return sorted(entries, key=lambda e: e.get("logged_at", ""), reverse=True)


def is_paused(result: dict[str, Any]) -> bool:
    return bool(result.get("__interrupt__"))


def pending_request(result: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The current interrupt's payload (await_north_star's or
    await_elicitation's shape, whichever this session is paused at) --
    None once the session has produced a backlog entry and finished."""
    interrupts = result.get("__interrupt__") or []
    if not interrupts:
        return None
    payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
    return payload
