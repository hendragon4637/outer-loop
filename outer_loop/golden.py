"""
Golden-case capture, for real -- lifted out of scenarios/_golden.py now
that there's a real caller for it. See outer_loop_golden_set_design.md
for the fuller, still-PROPOSED design (draft -> review -> approve
lifecycle, package-level promotion, the `golden run` scoring command);
this module is deliberately only the smallest real slice of it:

    outer-loop golden capture <project_id> <run_number>

writes one GoldenCase, git-committed, to a real project's own
workspace/<project_id>/.outer_loop/golden/<case_id>.json -- built from
that run's own final task_spec + the evaluation findings it actually
produced. Nothing here scores anything against a stored suite; that's
`outer-loop golden run`, deliberately not built yet (there is nothing
real to run it against until capture exists and gets used).

capture_golden_case() itself started life in scenarios/_golden.py, proven
there against scenarios 1 & 2's real (if faked-evaluator) runs; it now
lives here as the canonical implementation, and scenarios/_golden.py
imports it back rather than keeping its own copy.

Escalated-run eligibility -- a real decision, not a comment
-------------------------------------------------------------
A promoted run always has a real per-criterion verdict: evaluate() ran,
every criterion passed, that's the golden answer. An escalated run
sometimes does and sometimes doesn't, and the design doc flagged this as
open (see its "Escalated-run eligibility" section):

  - `outer_loop_directory_tamper`, `spec_delta_output_invalid`,
    `evaluation_output_invalid` -- none of these are about whether an
    acceptance criterion passed or failed. The run never got a clean
    evaluation pass to encode a verdict from (tamper trips before
    evaluate ever runs meaningfully trusted; the other two are about an
    LLM producing malformed output, not about the artifact itself).
  - `stylistic_only_spec_delta` can be different: when it fires because
    evaluate() actually ran against the current task_spec, found real
    failures, and translate_spec_delta's fix attempt didn't keep a
    structural criterion -- the evaluation_findings on this run's final
    state ARE a genuine, human-checkable verdict. That's captured.

_capture_eligibility() below is where that decision actually lives now:
an explicit allowlist of escalation trigger_reasons known to carry a real
verdict (today: just `stylistic_only_spec_delta`), checked against, not
inferred from "well, evaluation_findings happens to be non-empty" --
because spec_delta_output_invalid can also have non-empty
evaluation_findings sitting in state (left over from the evaluate() call
that preceded it) and that's exactly the case the design doc says isn't
eligible. Unrecognized/future trigger_reasons fail closed (refused, not
silently allowed) until a real decision is made about them here.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from . import git_ops

GOLDEN_SUBDIR = "golden"
NORTHSTAR_GOLDEN_SUBDIR = "golden/northstar"

# Escalation trigger_reasons known today to carry a real, per-criterion
# verdict on this run's final task_spec -- see module docstring. Anything
# not in this set is refused, including trigger_reasons that exist in
# state.Escalation's Literal but aren't reachable in nodes.py yet
# (structural_precondition_repeated_failure, simulated_real_disagreement,
# north_star_unachievable, low_elicitation_confidence): adding a real code
# path for one of those is exactly the moment to also decide, here,
# whether it belongs in this set -- not before.
_ELIGIBLE_ESCALATION_REASONS = frozenset({"stylistic_only_spec_delta"})


class GoldenCaptureNotEligible(Exception):
    """Raised when a run's final state has no real per-criterion verdict
    to capture -- still in progress, or an escalation type that never got
    a clean evaluation pass. Always carries a human-readable reason."""


class GoldenCaptureReasoningMismatch(GoldenCaptureNotEligible):
    """Raised specifically when a review's verdict agrees with the judge
    but its reasoning_agree is explicitly False -- the one case this
    whole mechanism exists to keep out of the golden set (see
    state.FindingReview's reasoning_agree docstring). A subclass of
    GoldenCaptureNotEligible, not a sibling: existing callers that catch
    the base class (cli.py, mcp_server.py) already refuse correctly
    without needing to know this specific reason exists; a caller that
    wants to distinguish "not finished yet" from "refused, bad reasoning"
    can catch this subclass specifically.

    This is a real, non-bypassable refusal, not a warning -- the whole
    point of reasoning_agree is that a verdict-agree/reasoning-disagree
    case looks exactly like a clean golden example without this check,
    so there is no --force equivalent for it the way there is for an
    on-disk filename collision (see write_golden_from_review's `force`).
    If a human genuinely wants this case captured anyway (e.g. to
    document the failure mode itself rather than as a trustworthy
    example), that's a case for a plain note/Observation, not a golden
    entry that future retrieval would treat as a reliable example."""


def capture_golden_case(
    *,
    case_id: str,
    source_commit: str,
    task_spec: dict,
    findings: list[dict],
    corrections: Optional[dict[str, tuple[bool, str]]] = None,
) -> dict:
    """Builds a GoldenCase dict from a run's actual task_spec plus the
    evaluator findings it actually produced.

    `corrections` maps acceptance_criterion_id -> (human_pass,
    human_reason) for any criterion where the human's verdict differs
    from what the evaluator said. Omit an entry to accept the evaluator's
    own finding as the golden answer -- most captured cases will have no
    corrections at all; that's the expected, common case, not a gap.

    Lighter than the full design doc's schema on purpose: no
    status/drafted_by/reviewed_by -- there's no draft/review ceremony at
    this minimal tier (see outer_loop_golden_set_design.md's Lifecycle
    section for what a fuller implementation would add on top)."""
    corrections = corrections or {}
    golden_result = []
    for f in findings:
        cid = f["acceptance_criterion_id"]
        if cid in corrections:
            human_pass, human_reason = corrections[cid]
            golden_result.append(
                {"acceptance_criterion_id": cid, "pass": human_pass, "reason": human_reason}
            )
        else:
            golden_result.append(
                {"acceptance_criterion_id": cid, "pass": f["pass"], "reason": f.get("reason", "")}
            )
    return {
        "case_id": case_id,
        "source_commit": source_commit,
        "task_spec": task_spec,
        "golden_evaluation_result": golden_result,
    }


# ---------------------------------------------------------------------------
# Review-driven capture (v3) -- a second, independent path into golden/,
# alongside capture_from_run's escalation-eligibility path above. Not
# gated by _ELIGIBLE_ESCALATION_REASONS at all: a human-reviewed finding
# already IS a real, human-checked verdict, by construction, regardless
# of what run/audit produced it or how that run/audit ended. See
# review.py for how a FindingReview gets recorded in the first place.
# ---------------------------------------------------------------------------

def _refuse_if_reasoning_mismatch(review: dict) -> None:
    """Shared guard for both review-driven builders below -- see
    GoldenCaptureReasoningMismatch's own docstring for why this refuses
    outright rather than capturing with a warning. Only fires when
    verdict=="agree" and reasoning_agree is explicitly False; a missing
    opinion (None) or a disagreeing verdict (where reasoning_agree is
    typically left unset -- see state.FindingReview) both pass through
    unchanged, same as before this field existed."""
    if review.get("verdict") == "agree" and review.get("reasoning_agree") is False:
        raise GoldenCaptureReasoningMismatch(
            f"review {review.get('review_id', '<unknown>')!r} agrees on verdict but "
            "reasoning_agree=False -- the judge reached the right answer for a reason "
            "the human didn't actually endorse. Refusing to capture this as a golden "
            "example; it would teach future retrieval the wrong lesson while looking "
            "like a clean agreement. Log a plain Observation/note instead if this "
            "failure mode itself is worth recording."
        )


def capture_run_golden_from_review(
    *, case_id: str, source_commit: str, task_spec: dict, review: dict, finding: dict,
    artifact_ref: Optional[dict] = None,
) -> dict:
    """Same GoldenCase shape capture_golden_case produces (case_id,
    source_commit, task_spec, golden_evaluation_result), plus two
    optional top-level fields -- so golden/ stays one uniform shape
    regardless of how a case got there -- just driven by one
    human-reviewed finding instead of a whole finished run's
    eligibility. Uses the human's own verdict (review['human_pass']),
    not the judge's, as the golden answer -- independent of whether the
    review agreed or disagreed with the judge; a labeled disagreement is
    exactly as valuable a golden example as a confirmed agreement, maybe
    more so (see the blueprint's review/calibration discussion).

    artifact_ref: an optional pointer to the actual artifact a human
    judged against (a screenshot, a rendered clip, a floor-plan image,
    a motion trace -- whatever the domain's qualitative criteria need),
    not just the finding's text reason. Nothing here uploads or
    validates it -- a caller-supplied dict (e.g. {"kind": "screenshot",
    "path": "..."}), stored as-is so retrieval can surface it later
    alongside the text verdict, same as task_spec is stored as-is.

    Raises GoldenCaptureReasoningMismatch if the review's verdict agrees
    but its reasoning_agree is explicitly False -- see that exception's
    own docstring."""
    _refuse_if_reasoning_mismatch(review)
    record = {
        "case_id": case_id,
        "source_commit": source_commit,
        "task_spec": task_spec,
        "golden_evaluation_result": [
            {
                "acceptance_criterion_id": finding["acceptance_criterion_id"],
                "pass": review["human_pass"],
                "reason": review.get("note") or finding.get("reason", ""),
            }
        ],
        "reasoning_agree": review.get("reasoning_agree"),
    }
    if artifact_ref is not None:
        record["artifact_ref"] = artifact_ref
    return record


def capture_northstar_golden_from_review(
    *, case_id: str, source_commit: str, audit_id: str, criterion: dict, review: dict, finding: dict,
    artifact_ref: Optional[dict] = None,
) -> dict:
    """North-star-level equivalent of capture_run_golden_from_review --
    a genuinely separate, new shape (no existing GoldenCase to stay
    compatible with at this level), stored under golden/northstar/ so
    it's never confused with a run-scoped GoldenCase. Left as two
    distinct shapes deliberately rather than guessing at a
    generalization with only one real audit mechanism to go on -- see
    the blueprint's open question on whether these should eventually
    unify. Same artifact_ref/reasoning_agree additions and the same
    GoldenCaptureReasoningMismatch refusal as the run-scoped builder
    above -- see its docstring."""
    _refuse_if_reasoning_mismatch(review)
    record = {
        "case_id": case_id,
        "source_commit": source_commit,
        "audit_id": audit_id,
        "north_star_acceptance_criterion": criterion,
        "golden_evaluation_result": [
            {
                "acceptance_criterion_id": finding["acceptance_criterion_id"],
                "pass": review["human_pass"],
                "reason": review.get("note") or finding.get("reason", ""),
                # Level 7: which kind of label this is, and what the judge said, so
                # the authority ladder can use blind labels only
                **({"provenance": review["provenance"]} if review.get("provenance") else {}),
                **({"judge_verdict": finding.get("verdict")} if finding.get("verdict") else {}),
            }
        ],
        "reasoning_agree": review.get("reasoning_agree"),
    }
    if review.get("provenance"):
        record["provenance"] = review["provenance"]
    if review.get("selection"):
        record["selection"] = review["selection"]
    if artifact_ref is not None:
        record["artifact_ref"] = artifact_ref
    return record


def write_golden_from_review(
    base_dir: Path, project_id: str, *, scope: str, golden_record: dict, force: bool = False
) -> tuple[dict, Path]:
    """Shared write/commit path for both builders above -- same
    exists/force/no-op-on-identical-content rules as capture_from_run."""
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")

    subdir = GOLDEN_SUBDIR if scope == "run" else NORTHSTAR_GOLDEN_SUBDIR
    case_id = golden_record["case_id"]
    target = workspace_path / git_ops.OUTER_LOOP_DIR / subdir / f"{case_id}.json"
    new_content = git_ops.dump_json(golden_record)
    if target.exists():
        if not force:
            raise FileExistsError(
                f"golden case {case_id!r} already exists at {target} -- pass force=True "
                "(--force on the CLI) to overwrite, or a different case_id"
            )
        if target.read_text() == new_content:
            return golden_record, target

    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {f"{subdir}/{case_id}.json": new_content},
        message=f"outer-loop: capture golden case {case_id} (from review)",
    )
    return golden_record, target


def list_golden_cases(base_dir: Path, project_id: str, *, scope: str = "run") -> list[dict[str, Any]]:
    """Read-only: every GoldenCase on file for a project, scope="run"
    (golden/) or scope="audit" (golden/northstar/) -- the reader that was
    missing until now. Every capture path (capture_from_run,
    write_golden_from_review) only ever wrote; nothing read the set back
    as a list, because there was no real caller needing a replay-able
    collection yet -- golden_runner.py is that caller. Returns [] for a
    project with no captures yet, same "absence is not an error"
    convention as list_reviews/list_observations elsewhere."""
    subdir = GOLDEN_SUBDIR if scope == "run" else NORTHSTAR_GOLDEN_SUBDIR
    golden_dir = Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / subdir
    if not golden_dir.exists():
        return []
    return [json.loads(p.read_text()) for p in sorted(golden_dir.glob("*.json"))]


def _capture_eligibility(state: dict) -> tuple[str, dict, list[dict]]:
    """Returns (source_commit, task_spec, findings) for a finished run's
    state if it has a real per-criterion verdict worth capturing, else
    raises GoldenCaptureNotEligible naming exactly why. See module
    docstring for the escalation-eligibility decision this encodes."""
    outcome = state.get("outcome")
    if outcome is None:
        raise GoldenCaptureNotEligible(
            "run is still in progress (not finished yet) -- nothing to capture"
        )

    task_spec = state.get("task_spec") or {}

    if outcome == "promoted":
        findings = state.get("evaluation_findings") or []
        if not findings:
            raise GoldenCaptureNotEligible(
                "run promoted but has no evaluation_findings on record -- nothing to capture a verdict from"
            )
        source_commit = state.get("promoted_commit_sha")
        if not source_commit:
            # Checkpoints written before promoted_commit_sha entered the
            # state schema carry no record of the merge (langgraph drops
            # undeclared keys) -- recover the run's promote-merge commit
            # from master's history instead of refusing outright.
            try:
                workspace = Path(state["workspace_path"])
                branch = state.get("run_branch", "")
                log = git_ops.run_git(
                    ["log", "--merges", "--format=%H", "-1",
                     f"--grep=promote: {branch}", "master"],
                    cwd=workspace,
                )
            except Exception:
                log = ""
            source_commit = log.strip() or None
        if not source_commit:
            raise GoldenCaptureNotEligible(
                "promoted run predates promoted_commit_sha tracking and no promote "
                "merge commit was found on master -- cannot determine source_commit"
            )
        return source_commit, task_spec, findings

    if outcome != "escalated":
        raise GoldenCaptureNotEligible(f"unrecognized outcome {outcome!r} -- refusing to guess")

    escalation = state.get("escalation") or {}
    reason = escalation.get("trigger_reason")
    if reason not in _ELIGIBLE_ESCALATION_REASONS:
        raise GoldenCaptureNotEligible(
            f"escalation trigger_reason={reason!r} has no real per-criterion verdict to capture "
            f"(only {sorted(_ELIGIBLE_ESCALATION_REASONS)} do, today) -- see "
            "outer_loop_golden_set_design.md's 'Escalated-run eligibility' open question, "
            "now decided (for these reasons) in outer_loop/golden.py"
        )

    findings = state.get("evaluation_findings")
    if not findings:
        raise GoldenCaptureNotEligible(
            f"escalation trigger_reason={reason!r} has no evaluation_findings on this run's final "
            "state -- nothing to capture a verdict from"
        )

    current_ids = {c["id"] for c in task_spec.get("acceptance_criteria", [])}
    finding_ids = {f["acceptance_criterion_id"] for f in findings}
    if finding_ids != current_ids:
        raise GoldenCaptureNotEligible(
            "evaluation_findings on this run's final state don't match the final task_spec's "
            "acceptance_criteria -- almost certainly stale findings left over from an earlier "
            "task_spec version; refusing to capture a mismatched golden case"
        )

    worktree_path = Path(state["worktree_path"])
    return git_ops.get_commit_sha(worktree_path), task_spec, findings


def capture_from_run(
    graph,
    config: dict,
    *,
    project_id: str,
    run_number: int,
    base_dir: Path,
    case_id: Optional[str] = None,
    corrections: Optional[dict[str, tuple[bool, str]]] = None,
    force: bool = False,
) -> tuple[dict, Path]:
    """The real thing `outer-loop golden capture` calls. `graph`/`config`
    are a built per-run graph + its config (same shape as everywhere else
    in this package -- see cli.py), already pointed at project_id/run_number.

    Raises FileNotFoundError if no such run exists at all,
    GoldenCaptureNotEligible if it exists but hasn't finished or has no
    real verdict to capture (see _capture_eligibility), and
    FileExistsError if a case with this case_id is already on disk and
    force isn't set.

    Returns (golden_case, path_written)."""
    snapshot = graph.get_state(config)
    state = snapshot.values
    if not state.get("project_id"):
        raise FileNotFoundError(f"no such run: {project_id}/run-{run_number} under {base_dir}")
    if snapshot.next:
        raise GoldenCaptureNotEligible(
            f"{project_id}/run-{run_number} is still paused at {snapshot.next[0]!r} -- "
            "nothing to capture until it finishes (promoted or escalated)"
        )

    source_commit, task_spec, findings = _capture_eligibility(state)

    resolved_case_id = case_id or f"golden-{project_id}-run{run_number}-{source_commit[:7]}"
    golden_case = capture_golden_case(
        case_id=resolved_case_id,
        source_commit=source_commit,
        task_spec=task_spec,
        findings=findings,
        corrections=corrections,
    )

    workspace_path = base_dir / "workspace" / project_id
    target = workspace_path / git_ops.OUTER_LOOP_DIR / GOLDEN_SUBDIR / f"{resolved_case_id}.json"
    new_content = git_ops.dump_json(golden_case)
    if target.exists():
        if not force:
            raise FileExistsError(
                f"golden case {resolved_case_id!r} already exists at {target} -- pass force=True "
                "(--force on the CLI) to overwrite, or a different case_id"
            )
        if target.read_text() == new_content:
            # force re-capture that happens to produce byte-identical
            # content -- nothing has actually changed, so there's nothing
            # to commit; `git commit` with no staged changes would fail
            # here, which isn't a real error to surface for an otherwise
            # legitimate no-op re-capture.
            return golden_case, target

    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {f"{GOLDEN_SUBDIR}/{resolved_case_id}.json": new_content},
        message=f"outer-loop: capture golden case {resolved_case_id}",
    )
    return golden_case, target
