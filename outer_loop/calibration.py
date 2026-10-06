"""
The real, callable entrypoint for calibration_graph.run_calibration_cycle
-- lifted out to its own module the same way golden.py sits in front of
scenarios/_golden.py's scoring: calibration_graph.py stays the pure
function (LLM prompt + kappa, no filesystem/git knowledge at all); this
module is the plumbing that finds a run's real_observations and
evaluation_findings on disk, loads the persona being calibrated, calls
the cycle, and writes a durable, git-backed record of the result --
mirroring every other real record in this codebase (an observation, a
golden case, a review): nothing calibration-related lived anywhere but
an LLM response before this, so there was nothing to look back at later.

Batching scope, stated plainly (a real decision, not an oversight -- see
golden.py's own docstring for the same discipline): CALIBRATION_ANALYST
is framed as "real_observations ... since the last calibration_cycle"
(prompts.py), but nothing in this codebase partitions observations by
calibration cycle yet -- there is no "last cycle ran at observation N"
pointer anywhere. run_cycle_for_run below is therefore v1: it passes
*every* observation on file for the given run_id, every time. Once
calibration cycles are actually run repeatedly against the same run in
practice, the next real decision is exactly what a design doc would
flag as open: whether to mark observations as consumed, filter by
logged_at against the previous cycle record's timestamp (the calibration
records this module now writes to disk are exactly what a future
implementation would read back for that), or something else -- not
guessed at here.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from uuid import uuid4

from . import backlog_graph as backlog_graph_mod
from . import git_ops
from . import review as review_mod
from .calibration_graph import run_calibration_cycle
from .kappa import cohens_kappa

CALIBRATION_SUBDIR = "calibration"
REVIEW_CALIBRATION_SUBDIR = "review_calibration"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_persona_pool(workspace_path: Path) -> list[dict[str, Any]]:
    raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/personas.json")
    return json.loads(raw) if raw else []


def _load_run_findings(base_dir: Path, project_id: str, run_number: int) -> list[dict[str, Any]]:
    """A run's own evaluation_findings.json, from its worktree -- same
    never-overwritten home _resolve_run_target relies on in cli.py, for
    the same reason (master's copy only ever reflects the latest
    promoted run)."""
    path = base_dir / "worktrees" / project_id / f"run-{run_number}" / git_ops.OUTER_LOOP_DIR / "evaluation_findings.json"
    if not path.exists():
        raise FileNotFoundError(
            f"no evaluation_findings.json for {project_id}/run-{run_number} at {path} -- "
            "this run needs to have actually reached evaluate() before it has anything to calibrate against"
        )
    return json.loads(path.read_text())


def run_cycle_for_run(
    base_dir: Path,
    project_id: str,
    run_number: int,
    *,
    persona_id: str,
    min_batch_size: int = 8,
) -> dict[str, Any]:
    """Runs one calibration cycle for a promoted run's own persona
    against every observation on file for it (see module docstring's
    batching-scope note), and writes a git-backed
    workspace/<project_id>/.outer_loop/calibration/<cycle_id>.json
    record of the result -- agreement_score, kappa, and (if proposed) the
    new persona version -- so a calibration run leaves a real trace the
    same way a golden capture or a logged observation does, instead of
    only ever existing in whatever chat produced it.

    A proposed new_persona is appended to personas.json alongside the
    existing pool, never replacing current_persona in place -- same
    "existing personas are never edited, only added to" convention
    backlog_nodes.await_elicitation already follows for human-supplied
    personas; calibration_graph.run_calibration_cycle's own "forward-
    referencing only, never a rollback" rule is what makes this safe to
    always append rather than ever needing to decide in-place-or-not.

    Raises FileNotFoundError if the project or run doesn't exist yet (or
    the run has no evaluation_findings.json -- see _load_run_findings),
    ValueError if persona_id isn't in this project's persona pool."""
    base_dir = Path(base_dir)
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")

    persona_pool = _load_persona_pool(workspace_path)
    current_persona = next((p for p in persona_pool if p.get("id") == persona_id), None)
    if current_persona is None:
        raise ValueError(
            f"no persona {persona_id!r} in {project_id}'s persona pool "
            f"(known ids: {sorted(p.get('id') for p in persona_pool)})"
        )

    run_id = f"{project_id}/run-{run_number}"
    real_observations = [
        o for o in backlog_graph_mod.list_observations(base_dir, project_id) if o.get("run_id") == run_id
    ]
    evaluation_findings = _load_run_findings(base_dir, project_id, run_number)

    cycle_result = run_calibration_cycle(
        project_id=project_id,
        real_observations=real_observations,
        evaluation_findings=evaluation_findings,
        current_persona=current_persona,
        min_batch_size=min_batch_size,
    )

    cycle_id = f"{project_id}-calibration-{uuid4().hex[:8]}"
    record = {
        "cycle_id": cycle_id,
        "project_id": project_id,
        "run_id": run_id,
        "persona_id": persona_id,
        "observation_count": len(real_observations),
        "ran_at": _now(),
        **cycle_result,
    }

    files = {f"{CALIBRATION_SUBDIR}/{cycle_id}.json": git_ops.dump_json(record)}
    updated_pool: Optional[list[dict[str, Any]]] = None
    if cycle_result.get("new_persona"):
        updated_pool = persona_pool + [cycle_result["new_persona"]]
        files["personas.json"] = git_ops.dump_json(updated_pool)

    git_ops.write_and_commit_outer_loop_files(
        workspace_path, files, message=f"outer-loop: calibration cycle {cycle_id} ({cycle_result['status']})"
    )
    return record


def list_cycles(base_dir: Path, project_id: str) -> list[dict[str, Any]]:
    """Read-only: every calibration cycle recorded for a project, newest
    first -- same pattern as list_observations/list_backlog."""
    cal_dir = Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / CALIBRATION_SUBDIR
    if not cal_dir.exists():
        return []
    entries = [json.loads(p.read_text()) for p in cal_dir.glob("*.json")]
    return sorted(entries, key=lambda e: e.get("ran_at", ""), reverse=True)


# ---------------------------------------------------------------------------
# Review-based calibration -- a second, deliberately separate calibration
# mechanism from run_cycle_for_run above, not a replacement for it. See
# outer_loop_golden_set_design.md's own framing: "Three mechanisms now
# measure 'is the outer loop getting it right,' and they deliberately
# don't share machinery, because they're checking different things
# against different kinds of ground truth." run_cycle_for_run pairs real-
# world observations against a run's evaluation findings, via an LLM
# analyst, and is fundamentally about whether a persona's judgment holds
# up against what actually happened. This pairs a human's own read of a
# finding (FindingReview -- see state.py / review.py) against the
# finding the judge itself produced, with no LLM involved at all: verdict
# ("agree"/"disagree") already *is* the comparison, recorded at review
# time, so there's nothing left to infer -- just tally and run kappa.
#
# Scoped to scope="audit" reviews specifically (not "run") -- matching
# the audit-first priority the rest of this codebase's calibration/
# scoring work has settled on (see status.get_project_score's own
# audit_score/calibration_cycles split). A run-scoped equivalent would be
# a straightforward, symmetric extension of the same _tally_reviews
# helper below if a real need for it shows up later; not built until it
# does.
# ---------------------------------------------------------------------------

def _reviewer_kind(reviewer: str) -> str:
    """The explicit grouping key: exactly the literal value "auto"
    (case/whitespace-insensitive) buckets as "auto"; anything else --
    a real name, an id, or the empty string nothing set explicitly --
    buckets as "human". Binary on purpose, mirroring how this codebase
    talks about the two reviewer identities everywhere else (me vs you):
    never a third bucket, never blended into one combined number that
    would hide which kind of reviewer actually produced it."""
    return "auto" if reviewer.strip().lower() == "auto" else "human"


def _derive_judge_pass(review: dict[str, Any]) -> bool:
    """FindingReview never stores the original finding's own `pass`
    value (see state.FindingReview's docstring -- deliberately not a
    mutation or a copy of the finding), but `verdict` already encodes
    the comparison: "agree" means the judge's pass/fail matched the
    human's, "disagree" means it's the opposite. Re-deriving it this way
    needs no second file read against evaluation_findings.json at the
    review's own commit_sha -- verdict alone is sufficient and is
    exactly what was recorded at review time, not re-inferred later."""
    human_pass = bool(review["human_pass"])
    return human_pass if review["verdict"] == "agree" else (not human_pass)


def tally_reviews(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    """count, agreement_score, and kappa for one homogeneous batch of
    FindingReview dicts -- no LLM call, no min_batch_size gate (kappa.py's
    own cohens_kappa already returns None, honestly, for <2 pairs or a
    single unanimous label, rather than this function inventing a second
    threshold on top of it). Pure and read-only -- no filesystem/git
    access at all -- so it's safe to call as many times as a caller
    likes, including a rollup spanning far more reviews than any single
    audit ever committed (see status.get_operator_score, the only
    caller that does that today).

    reasoning_agreement_rate/reasoning_count are a second, deliberately
    different kind of statistic from agreement_score/kappa above, not a
    parallel "reasoning kappa" -- kappa needs two *independently arrived
    at* categorical labels to correct for chance agreement between (e.g.
    the judge's derived pass and the human's human_pass, above); a
    review's reasoning_agree is already the human's own single verdict on
    the judge's reasoning, with no second, independent rater to pair it
    against, so there's no chance-agreement baseline to correct for.
    Reporting a "kappa" here would silently imply a statistical property
    that isn't real. reasoning_agreement_rate is therefore a plain
    proportion (same honest-accounting spirit as kappa.py's own
    docstring), computed only over reviews that actually recorded an
    opinion -- reasoning_count is how many that was, out of `count`, so a
    low reasoning_count (most reviewers never weighed in on reasoning) is
    visible rather than silently diluting the rate. None (not 0.0) when
    reasoning_count is 0, same "absence of signal is not a zero score"
    rule kappa.py's cohens_kappa already follows."""
    count = len(reviews)
    if count == 0:
        return {
            "count": 0, "agreement_score": None, "kappa": None,
            "reasoning_agreement_rate": None, "reasoning_count": 0,
        }
    agree_count = sum(1 for r in reviews if r["verdict"] == "agree")
    pairs = [(_derive_judge_pass(r), bool(r["human_pass"])) for r in reviews]
    reasoning_opinions = [r["reasoning_agree"] for r in reviews if r.get("reasoning_agree") is not None]
    reasoning_count = len(reasoning_opinions)
    reasoning_agreement_rate = (
        sum(1 for v in reasoning_opinions if v) / reasoning_count if reasoning_count else None
    )
    return {
        "count": count,
        "agreement_score": agree_count / count,
        "kappa": cohens_kappa(pairs),
        "reasoning_agreement_rate": reasoning_agreement_rate,
        "reasoning_count": reasoning_count,
    }


def split_reviews_by_reviewer_kind(reviews: list[dict[str, Any]]) -> dict[str, Any]:
    """The shared "overall/auto/human, never blended" split -- used by
    run_review_calibration_for_audit (one audit's own reviews) and by
    status.get_operator_score (every scope="audit" review across every
    project, combined). Pure and read-only, same as tally_reviews."""
    auto_reviews = [r for r in reviews if _reviewer_kind(r.get("reviewer", "")) == "auto"]
    human_reviews = [r for r in reviews if _reviewer_kind(r.get("reviewer", "")) == "human"]
    return {
        "overall": tally_reviews(reviews),
        "auto": tally_reviews(auto_reviews),
        "human": tally_reviews(human_reviews),
    }


def run_review_calibration_for_audit(
    base_dir: Path, project_id: str, audit_id: str
) -> dict[str, Any]:
    """Tallies every scope="audit" FindingReview on file for one audit,
    split by reviewer kind (see _reviewer_kind) into "auto" and "human"
    buckets that are computed and reported separately and never averaged
    or blended together into one number -- an "auto" agreement_score of
    0.9 and a "human" agreement_score of 0.4 on the same audit is exactly
    the kind of divergence this split exists to surface, not hide behind
    a combined 0.65. "overall" is reported alongside them purely for
    total-volume visibility (how many reviews exist at all); it is never
    the number to act on in place of the two split ones.

    Writes a durable, git-backed
    workspace/<project_id>/.outer_loop/review_calibration/<id>.json
    record, same append-only convention as run_cycle_for_run's own
    calibration/ records -- a separate subdirectory, deliberately, since
    these are a different kind of record (see module section docstring).

    Raises FileNotFoundError if the project doesn't exist. An audit with
    zero recorded reviews is not an error -- it returns a record with
    both buckets at count=0, same "absence is the third state, not a
    failure" convention as an unreviewed finding itself (see
    state.FindingReview's docstring)."""
    base_dir = Path(base_dir)
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")

    all_reviews = review_mod.list_reviews(workspace_path)
    audit_reviews = [r for r in all_reviews if r["scope"] == "audit" and r["scope_id"] == audit_id]

    cycle_id = f"{project_id}-review-calibration-{uuid4().hex[:8]}"
    record = {
        "cycle_id": cycle_id,
        "project_id": project_id,
        "scope": "audit",
        "scope_id": audit_id,
        "ran_at": _now(),
        **split_reviews_by_reviewer_kind(audit_reviews),
    }

    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {f"{REVIEW_CALIBRATION_SUBDIR}/{cycle_id}.json": git_ops.dump_json(record)},
        message=f"outer-loop: review calibration {cycle_id} (audit/{audit_id})",
    )
    return record


def list_review_calibrations(base_dir: Path, project_id: str) -> list[dict[str, Any]]:
    """Read-only: every review-calibration record on file for a project,
    newest first -- same pattern as list_cycles, deliberately a separate
    list from it (see module section docstring)."""
    cal_dir = Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / REVIEW_CALIBRATION_SUBDIR
    if not cal_dir.exists():
        return []
    entries = [json.loads(p.read_text()) for p in cal_dir.glob("*.json")]
    return sorted(entries, key=lambda e: e.get("ran_at", ""), reverse=True)
