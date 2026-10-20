"""
Human review of an EvaluationFinding's verdict -- agree/disagree plus an
independent pass/fail, non-blocking (a side-channel annotation, never a
graph node -- same "plain fact, not a workflow step with a next action a
router needs to branch on" reasoning backlog_graph.log_observation
already follows for observations). Applies uniformly to a run's own
findings and a north-star audit's findings.

The caller picks `target_path`: whichever worktree/workspace already
holds the finding being reviewed --

  - a run's own worktree (worktrees/<project_id>/run-N/), for an
    unpromoted or escalated run's findings
  - the project's workspace (workspace/<project_id>/), for a promoted
    run's findings (merged into master by promote()) or a north-star
    audit's findings (which only ever live on master to begin with)

-- since a review belongs next to the finding it's about, same
convention .outer_loop/ already follows everywhere else in this
package.

Absence of a FindingReview for a given (scope, scope_id,
acceptance_criterion_id) IS "unreviewed" -- there's no explicit
unreviewed value stored anywhere; see state.FindingReview's docstring.
Deliberately no score field anywhere in this module: a human reviewer
only ever sees/produces pass|fail + agree|disagree, never a number.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from pydantic import ValidationError

from . import flags, git_ops
from .state import FindingReview

REVIEWS_SUBDIR = "reviews"
COMMITS_SUBDIR = "review_commits"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_review(
    target_path: Path,
    *,
    scope: str,
    scope_id: str,
    acceptance_criterion_id: str,
    commit_sha: str,
    human_pass: bool,
    verdict: str,
    reasoning_agree: Optional[bool] = None,
    note: str = "",
    reviewer: str = "",
    commit_id: Optional[str] = None,
    selection: Optional[dict] = None,
) -> dict[str, Any]:
    """Writes and commits one FindingReview under target_path's own
    .outer_loop/reviews/. Validated before ever touching disk, same
    fail-fast-and-synchronous rule as every other manual handoff in this
    package. Repeatable on purpose -- reviewing the same criterion twice
    just adds a second review_id, rather than overwriting the first; the
    full history of what humans thought over time is the point, not just
    the latest opinion.

    reasoning_agree: optional, independent of verdict -- see
    state.FindingReview's own docstring for why this is a second axis
    rather than folded into verdict, and golden.
    GoldenCaptureReasoningMismatch for the one place it changes behavior
    downstream (refusing to promote a verdict-agree/reasoning-disagree
    case into the golden set)."""
    review_id = f"review-{uuid4().hex[:8]}"
    provenance = None
    if flags.enabled("OUTER_LOOP_L7_PROVENANCE"):
        if commit_id:
            c = load_commit(target_path, commit_id)
            if (c["scope"], c["scope_id"], c["acceptance_criterion_id"]) != (scope, scope_id, acceptance_criterion_id):
                raise ValueError(f"commit {commit_id} was made for {c['scope_id']}/{c['acceptance_criterion_id']}, not this finding")
            if bool(c["human_pass"]) != bool(human_pass):
                raise ValueError(
                    f"the review says human_pass={human_pass} but verdict {c['human_pass']} was committed before reveal "
                    "-- record the committed verdict, or discard the commit and mark the review as discussed"
                )
            provenance = "committed_first" if c.get("anchored") else "blind"
        else:
            provenance = "discussed"
    try:
        validated = FindingReview(
            review_id=review_id,
            scope=scope,
            scope_id=scope_id,
            acceptance_criterion_id=acceptance_criterion_id,
            commit_sha=commit_sha,
            human_pass=human_pass,
            verdict=verdict,
            reasoning_agree=reasoning_agree,
            note=note,
            reviewer=reviewer,
            reviewed_at=_now(),
            provenance=provenance,
            commit_id=commit_id if provenance in ("blind", "committed_first") else None,
            selection=selection,
        )
    except (ValidationError, TypeError) as exc:
        raise ValueError(f"review does not match FindingReview: {exc}") from exc

    if not Path(target_path).exists():
        raise FileNotFoundError(f"no such worktree/workspace: {target_path}")

    git_ops.write_and_commit_outer_loop_files(
        Path(target_path),
        {f"{REVIEWS_SUBDIR}/{review_id}.json": git_ops.dump_json(validated.model_dump())},
        message=f"outer-loop: review {review_id} ({scope}/{scope_id}/{acceptance_criterion_id}: {verdict})",
    )
    return validated.model_dump()


def commit_verdict(
    target_path: Path, *, scope: str, scope_id: str, acceptance_criterion_id: str, human_pass: bool,
    reviewer: str = "", anchored: bool = False, selection: Optional[dict] = None,
) -> dict[str, Any]:
    """Commit-before-reveal (Level 7): record the owner's own pass/fail for a
    finding *before* the judge's verdict/critique is shown, so the later review
    cannot have been anchored by it. ``anchored=False`` means nothing from the
    judge had been shown (provenance ``blind``); ``anchored=True`` means the
    judge's verdict (not its reasoning) was visible (``committed_first``).
    The record is a git commit of its own, so its timestamp orders it before the
    review that cites it; ``record_review(commit_id=...)`` refuses a review that
    contradicts it."""
    commit_id = f"commit-{uuid4().hex[:8]}"
    rec = {
        "commit_id": commit_id, "scope": scope, "scope_id": scope_id, "acceptance_criterion_id": acceptance_criterion_id,
        "human_pass": bool(human_pass), "reviewer": reviewer, "anchored": bool(anchored), "committed_at": _now(), "selection": selection,
    }
    if not Path(target_path).exists():
        raise FileNotFoundError(f"no such worktree/workspace: {target_path}")
    git_ops.write_and_commit_outer_loop_files(
        Path(target_path), {f"{COMMITS_SUBDIR}/{commit_id}.json": git_ops.dump_json(rec)},
        message=f"outer-loop: verdict committed before reveal ({scope}/{scope_id}/{acceptance_criterion_id})",
    )
    return rec


def load_commit(target_path: Path, commit_id: str) -> dict[str, Any]:
    p = Path(target_path) / git_ops.OUTER_LOOP_DIR / COMMITS_SUBDIR / f"{commit_id}.json"
    if not p.is_file():
        raise ValueError(f"no committed verdict {commit_id!r} under {target_path}")
    return json.loads(p.read_text())


def list_reviews(target_path: Path) -> list[dict[str, Any]]:
    """Read-only: every review on file under target_path, newest first --
    same pattern as backlog_graph.list_observations. A review's own git
    commit (from record_review) is already its durable record."""
    reviews_dir = Path(target_path) / git_ops.OUTER_LOOP_DIR / REVIEWS_SUBDIR
    if not reviews_dir.exists():
        return []
    entries = [json.loads(p.read_text()) for p in reviews_dir.glob("*.json")]
    return sorted(entries, key=lambda e: e.get("reviewed_at", ""), reverse=True)


def reviews_for_criterion(
    target_path: Path, acceptance_criterion_id: str, *, scope_id: str | None = None
) -> list[dict[str, Any]]:
    """Convenience filter over list_reviews -- every review recorded for
    one specific criterion, newest first. An empty list means
    "unreviewed", not "no opinion recorded" -- see module docstring.

    `scope_id` matters specifically for the audit case: every audit for
    a project shares the same target_path (the project's workspace), so
    a criterion_id alone isn't enough to tell two different audits'
    reviews of "the same" north-star criterion apart -- pass scope_id to
    scope the filter to one specific run/audit. A run's own reviews
    never need this (each run has its own separate worktree already)."""
    reviews = [r for r in list_reviews(target_path) if r["acceptance_criterion_id"] == acceptance_criterion_id]
    if scope_id is not None:
        reviews = [r for r in reviews if r["scope_id"] == scope_id]
    return reviews
