"""
Durable supporting material a human attaches for a harness to read
later -- design docs, API contracts, prior-incident notes, external
links, fixtures, or an excerpt of evidence surfaced while reviewing a
finding together. Lives at .outer_loop/references/, read-only from
every harness's point of view (see outer_loop_inner_loop_harness_
prompt.md / outer_loop_evaluation_plan_harness_prompt.md /
outer_loop_northstar_evaluation_plan_harness_prompt.md's own
references bullets, added before this module existed -- this is what
actually writes into the directory those bullets already point at).

**On-disk shape is deliberately not this module's own invention.** The
outer-loop-control-plane's server.py (a separate, already-real piece of
this system) implemented references first, directly against the
blueprint's §7.4 design, before this module existed: one directory per
reference (`references/<ref_id>/`), holding `metadata.json` plus a
`content.txt` and/or uploaded `files/...`. This module writes and reads
that exact same shape -- via `git_ops.write_and_commit_outer_loop_files`
instead of server.py's own hand-rolled write (this module only ever
writes text, so the shared helper covers it; server.py's version exists
because a browser upload is bytes, which that helper doesn't accept) --
so a reference attached from a Claude Desktop review conversation shows
up in the control-plane UI and vice versa, rather than the two systems
silently only being able to see their own writes. `metadata.json` here
adds a few optional fields (`linked_scope`/`linked_scope_id`/
`linked_acceptance_criterion_id`, for tying a reference back to the
specific finding it came up while discussing) beyond what server.py's
UI currently reads -- harmless to it, since it reads whatever
`metadata.json` holds and only renders the fields it knows about.

`scope` follows the same convention server.py's UI already established:
the literal string `"project"` for project-wide material, or a specific
`task_spec_id` to narrow it to one backlog entry/task -- the same
two-level scoping the harness prompts describe ("scoped to the whole
project as well as ones scoped just to this task").

Distinct from review.FindingReview.note: a review's note is a side-
remark buried inside one specific review record, visible only when
reading that review back. A Reference is independently discoverable
material a harness actually reads while doing its own work -- the
durable form of "evidence" surfaced during a review discussion, not
just a comment about it.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError

from . import git_ops

REFERENCES_SUBDIR = "references"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Reference(BaseModel):
    """See module docstring for the on-disk shape and why it matches
    outer-loop-control-plane/server.py's own references implementation
    rather than inventing a separate one. `content_preview` mirrors
    server.py's own truncation (first 400 chars) so a reference added
    from either side previews consistently in the control-plane UI."""

    id: str
    title: str
    scope: str = "project"  # "project", or a task_spec_id
    kind: str = "other"
    files: list[str] = Field(default_factory=list)  # relative paths
                                    # within this reference's own
                                    # directory -- always ["content.txt"]
                                    # from this module, since an MCP
                                    # tool call only ever carries text
    content_preview: Optional[str] = None
    added_at: str
    linked_scope: Optional[Literal["run", "audit"]] = None
    linked_scope_id: Optional[str] = None
    linked_acceptance_criterion_id: Optional[str] = None


def add_reference(
    target_path: Path,
    *,
    title: str,
    body: str,
    scope: str = "project",
    kind: str = "other",
    linked_scope: Optional[str] = None,
    linked_scope_id: Optional[str] = None,
    linked_acceptance_criterion_id: Optional[str] = None,
) -> dict[str, Any]:
    """Writes and commits one Reference under target_path's own
    .outer_loop/references/<id>/ (metadata.json + content.txt).
    Validated before ever touching disk, same fail-fast-and-synchronous
    rule as every other manual handoff in this package. target_path is
    always a project's workspace root -- a worktree only sees a
    reference if it was already committed to master *before* that
    worktree was cut, so references only ever help future runs/audits,
    never one already in flight (same reasoning as north_star.json/
    personas.json)."""
    if not title or not title.strip():
        raise ValueError("title must be a non-empty string")
    if not body or not body.strip():
        raise ValueError("body must be a non-empty string")
    if not scope or not scope.strip():
        raise ValueError("scope must be a non-empty string")
    if (linked_scope_id or linked_acceptance_criterion_id) and not linked_scope:
        raise ValueError("linked_scope is required when linked_scope_id or linked_acceptance_criterion_id is given")

    ref_id = f"ref-{uuid4().hex[:8]}"
    try:
        validated = Reference(
            id=ref_id,
            title=title,
            scope=scope,
            kind=kind or "other",
            files=["content.txt"],
            content_preview=body[:400],
            added_at=_now(),
            linked_scope=linked_scope,
            linked_scope_id=linked_scope_id,
            linked_acceptance_criterion_id=linked_acceptance_criterion_id,
        )
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"reference does not match Reference: {exc}") from exc

    if not Path(target_path).exists():
        raise FileNotFoundError(f"no such workspace: {target_path}")

    git_ops.write_and_commit_outer_loop_files(
        Path(target_path),
        {
            f"{REFERENCES_SUBDIR}/{ref_id}/content.txt": body,
            f"{REFERENCES_SUBDIR}/{ref_id}/metadata.json": git_ops.dump_json(validated.model_dump()),
        },
        message=f"outer-loop: reference {ref_id} ({title})",
    )
    return validated.model_dump()


def list_references(target_path: Path, *, scope: Optional[str] = None) -> list[dict[str, Any]]:
    """Read-only: every reference on file under target_path, newest
    first. scope filters to exactly that scope value (`"project"`, or
    one task_spec_id) when given; omitted, returns everything. Same
    directory-per-reference shape server.py's own list_references()
    reads -- see module docstring."""
    refs_dir = Path(target_path) / git_ops.OUTER_LOOP_DIR / REFERENCES_SUBDIR
    if not refs_dir.exists():
        return []
    entries = []
    for d in refs_dir.iterdir():
        if not d.is_dir():
            continue
        meta_path = d / "metadata.json"
        if meta_path.exists():
            entries.append(json.loads(meta_path.read_text()))
    if scope is not None:
        entries = [e for e in entries if e.get("scope") == scope]
    return sorted(entries, key=lambda e: e.get("added_at", ""), reverse=True)
