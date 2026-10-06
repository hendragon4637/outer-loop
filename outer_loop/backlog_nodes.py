"""
Nodes for the backlog-drafting graph (see backlog_graph.py). Produces a
project's north star (once, reused across every backlog entry from then
on) and its persona pool + backlog entries (drafted task specs), all
before any worktree or run exists.

await_north_star and await_elicitation are two separate interrupt()
pauses from the start -- not merged into one. They serve different
purposes (a project-wide vision statement vs. a specific candidate task)
and each produces its own separate file. route_entry skips
await_north_star entirely once a project already has one on file, which
is the common case after a project's first-ever backlog entry.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt

from . import git_ops


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def route_entry(state: dict) -> str:
    """North star is per-project, created once, never updated -- skip
    straight to await_elicitation whenever one is already on file."""
    return "await_elicitation" if state.get("north_star") else "await_north_star"


def await_north_star(state: dict, config: RunnableConfig) -> dict:
    """Pauses immediately. Only reached on a project's first-ever
    backlog-drafting session (see route_entry). Resumed via
    backlog_graph.supply_north_star(graph, config, north_star=...)."""
    supplied = interrupt(
        {
            "project_id": state["project_id"],
            "instructions": (
                "Produce this project's north star (str) -- a vision "
                "statement drafted once and reused across every backlog "
                "entry from now on, never edited afterward. Then call "
                "backlog_graph.supply_north_star(graph, config, north_star=...)."
            ),
        }
    )
    north_star = supplied["north_star"]

    workspace_path = Path(state["workspace_path"])
    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {"north_star.json": git_ops.dump_json({"north_star": north_star, "created_at": _now()})},
        message="outer-loop: north star (human-supplied)",
    )
    return {"north_star": north_star}


def await_elicitation(state: dict, config: RunnableConfig) -> dict:
    """Pauses immediately -- reached directly (the common case, once a
    project's north star already exists) or right after await_north_star
    on a project's first draft. Resumed via
    backlog_graph.supply_elicitation(graph, config, new_personas=...,
    task_spec_draft=...); produces exactly one new backlog entry."""
    supplied = interrupt(
        {
            "project_id": state["project_id"],
            "north_star": state["north_star"],
            "persona_pool": state.get("persona_pool") or [],
            "instructions": (
                "Review the persona pool above. Existing personas are "
                "never edited -- optionally add new ones (id, name, role, "
                "disposition) only if this task genuinely needs a user "
                "type not already covered. Then draft a task spec: "
                "objective_summary, acceptance_criteria "
                "([{id, persona_id, statement, classification}], at least "
                "one classification must be 'structural'), and an honest "
                "confidence ('low'/'medium'/'high'). Then call "
                "backlog_graph.supply_elicitation(graph, config, "
                "new_personas=[...], task_spec_draft={...})."
            ),
        }
    )
    new_personas = supplied.get("new_personas") or []
    task_spec_draft = supplied["task_spec_draft"]

    existing_pool = state.get("persona_pool") or []
    updated_pool = existing_pool + new_personas

    backlog_id = f"{state['project_id']}-backlog-{uuid4().hex[:8]}"
    backlog_entry = {
        "task_spec_id": backlog_id,
        "objective_summary": task_spec_draft["objective_summary"],
        "acceptance_criteria": task_spec_draft["acceptance_criteria"],
        "confidence": task_spec_draft["confidence"],
        "created_at": _now(),
    }

    files = {f"backlog/{backlog_id}.json": git_ops.dump_json(backlog_entry)}
    if new_personas:
        files["personas.json"] = git_ops.dump_json(updated_pool)

    workspace_path = Path(state["workspace_path"])
    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        files,
        message=f"outer-loop: backlog entry {backlog_id} (human-supplied)",
    )

    return {"persona_pool": updated_pool, "backlog_entry": backlog_entry}
