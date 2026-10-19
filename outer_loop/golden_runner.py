"""
Golden-set runner -- shadow-mode replay against a frozen, held-out set of
GoldenCases. This is `outer-loop golden run`, named as prospective in
outer_loop_golden_set_design.md ("deliberately not built yet (there is
nothing real to run it against until capture exists and gets used)") and
in golden.py's own docstring -- capture exists and gets used now, so this
is that real thing.

score_one/score_cases below started life as scenarios/_golden.py's
_score_one/score_golden_cases, proven there against scenarios 1, 2, 3 &
11's synthetic and real-run cases; they now live here as the canonical
implementation (same "lifted from scenario-local to canonical" move
golden.py's own docstring describes for capture_golden_case), and
scenarios/_golden.py imports them back under their old names so nothing
that already depends on it has to change. One real change in the move:
the per-criterion field is called `verdict_agree` here, not `agree` --
see state.FindingReview's reasoning_agree docstring for why this is
"verdict" now, a named axis, not the only axis.

Shadow mode, concretely: replay_golden_set checks out each case's own
source_commit into a disposable, detached worktree (git_ops.
create_readonly_worktree(..., ref=source_commit) -- see that function's
own docstring for the ref addition this needed) and hands that worktree
to the supplied evaluator callable. Nothing here writes into any
project's real run/audit state, same shadow-mode principle _harness.py's
step [10] and scenario_3 already established; this module generalizes it
from "one case, inline in a scenario" to "every approved case on file for
a project, as a real callable."

The evaluator is always caller-supplied, matching evaluation_runner.
run_promptfoo_eval's own `(worktree_path) -> list[EvaluationFinding-
shaped dict]` shape -- in production that's run_promptfoo_eval itself
(the real judge); in a test it's a fake/canned callable, exactly the
convention scenarios 1, 2, 3, 10 & 11 already use for testing graph
behavior without a real LLM call. This module never imports or calls
llm.py at all -- see calibration.tally_reviews's own reasoning_agreement_
rate docstring for the parallel discipline on the human-review side: a
verdict can be mechanically re-scored against a frozen answer; reasoning
quality cannot be, without either a human looking again or a second LLM
judging the first one's reasoning (a real, heavier option, deliberately
not built here -- see this module's own "what replay does NOT score"
note below).

What replay does NOT score: reasoning. A replayed case's candidate_reason
is reported side by side with the golden case's own stored reason (and
its reasoning_agree, if the case was captured from a review that
recorded one) purely for a human to glance at -- never auto-diffed into
a pass/fail or folded into any aggregate. Doing that would mean either
string/semantic matching (unreliable, and outer_loop_golden_set_design.
md's own Scoring section already declined exactly this for location/
verification_notes text) or a second LLM call to judge the first one's
reasoning (a real, heavier design a future module could add, not
invented here). calibration_diff.py's gate (see that module) is
therefore scoped to verdict_agree only, honestly -- not because
reasoning doesn't matter, but because this module has no trustworthy way
to re-derive it without a human in the loop again.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional
from uuid import uuid4

from . import git_ops
from .golden import list_golden_cases
from .kappa import cohens_kappa

Evaluator = Callable[[Path], list[dict]]


def score_one(golden_case: dict, worktree_path: Path, evaluator: Evaluator) -> dict:
    """Replays one case: invokes `evaluator(worktree_path)` and diffs its
    output per criterion against golden_case's own stored answer. Strict
    boolean pass/fail match only, per the design doc's scoring rule for
    evaluation_result -- same as before this module existed, just under
    a new field name (verdict_agree, not agree)."""
    candidate = {f["acceptance_criterion_id"]: f for f in evaluator(worktree_path)}
    per_criterion = []
    for golden_finding in golden_case["golden_evaluation_result"]:
        cid = golden_finding["acceptance_criterion_id"]
        cand = candidate.get(cid)
        if cand is None:
            per_criterion.append(
                {
                    "acceptance_criterion_id": cid,
                    "verdict_agree": False,
                    "golden_pass": golden_finding["pass"],
                    "candidate_pass": None,
                    "golden_reason": golden_finding.get("reason", ""),
                    "candidate_reason": "(candidate evaluator produced no finding for this criterion)",
                }
            )
            continue
        # Gate 1: a candidate "unknown" is never an agreement, even when
        # its two-valued `pass` happens to be False and the golden says
        # fail. It is reported as candidate_verdict="unknown".
        cand_verdict = cand.get("verdict") or ("pass" if cand["pass"] else "fail")
        verdict_agree = cand_verdict != "unknown" and (cand_verdict == "pass") == bool(golden_finding["pass"])
        per_criterion.append(
            {
                "acceptance_criterion_id": cid,
                "verdict_agree": verdict_agree,
                "golden_pass": golden_finding["pass"],
                "candidate_pass": cand["pass"],
                "candidate_verdict": cand_verdict,
                "golden_reason": golden_finding.get("reason", ""),
                "candidate_reason": cand.get("reason", ""),
            }
        )
    agreed = sum(1 for c in per_criterion if c["verdict_agree"])
    return {
        "case_id": golden_case["case_id"],
        "per_criterion": per_criterion,
        "agreed": agreed,
        "total": len(per_criterion),
    }


def score_cases(cases: list[tuple[dict, Path, Evaluator]]) -> dict:
    """Scores one or more golden cases and reports an aggregate
    agreement rate + kappa. `cases` is a list of (golden_case,
    worktree_path, evaluator) triples so a single call can mix cases
    from different sources/worktrees in one report."""
    results = [score_one(case, path, ev) for case, path, ev in cases]
    agreed = sum(r["agreed"] for r in results)
    total = sum(r["total"] for r in results)
    pairs = [
        (c["golden_pass"], "unknown" if c.get("candidate_verdict") == "unknown" else c["candidate_pass"])
        for r in results
        for c in r["per_criterion"]
        if c["candidate_pass"] is not None
    ]
    unknown = sum(1 for r in results for c in r["per_criterion"] if c.get("candidate_verdict") == "unknown")
    return {
        "cases": results,
        "agreed": agreed,
        "total": total,
        "unknown": unknown,
        "agreement_rate": (agreed / total) if total else None,
        "kappa": cohens_kappa(pairs),
    }


def print_score_report(report: dict, *, label: str = "golden run") -> None:
    rate = f" ({report['agreement_rate']:.0%})" if report.get("agreement_rate") is not None else " (no criteria scored)"
    kappa_str = f", kappa={report['kappa']:.3f}" if report.get("kappa") is not None else ", kappa=n/a"
    print(f"    {label}: {report['agreed']}/{report['total']} criteria agreed{rate}{kappa_str}")
    for case in report["cases"]:
        for c in case["per_criterion"]:
            mark = "agree   " if c["verdict_agree"] else "DISAGREE"
            print(
                f"      [{mark}] {case['case_id']} / {c['acceptance_criterion_id']}: "
                f"golden={c['golden_pass']} candidate={c['candidate_pass']}"
            )


def replay_golden_set(
    base_dir: Path,
    project_id: str,
    evaluator: Evaluator,
    *,
    scope: str = "run",
    case_ids: Optional[list[str]] = None,
    cleanup: bool = True,
) -> dict[str, Any]:
    """The real, callable entrypoint: replays every GoldenCase on file
    for a project (golden.list_golden_cases) against `evaluator`, in
    shadow mode -- each case's own source_commit is checked out into a
    fresh, disposable, detached worktree (git_ops.create_readonly_
    worktree(..., ref=source_commit)), never the project's live
    workspace or any run/audit worktree.

    `case_ids`, if given, replays only those case_ids (still errors if
    one doesn't exist) -- useful for scoping a replay to the cases a
    particular policy/retrieval change could plausibly affect, rather
    than always paying for the whole set.

    `cleanup=True` (default) removes each disposable worktree after
    scoring it, via `git worktree remove` -- unlike create_audit_worktree
    and create_run's worktrees (left in place so a human can inspect
    them later), a replay worktree is pure scratch: it's always
    reproducible again from the same source_commit, and a calibration
    loop may run this many times in a row, so leaving dozens of
    identical-content worktrees on disk would be pure waste, not a
    useful record. Pass cleanup=False to inspect one by hand.

    Raises FileNotFoundError if the project doesn't exist, or if
    case_ids names a case_id not on file. A project with zero golden
    cases returns a clean empty report (see score_cases([])), not an
    error -- same "absence is not a failure" convention as elsewhere in
    this package."""
    base_dir = Path(base_dir)
    workspace_path = base_dir / "workspace" / project_id
    if not workspace_path.exists():
        raise FileNotFoundError(f"no such project: {project_id}")

    cases = list_golden_cases(base_dir, project_id, scope=scope)
    if case_ids is not None:
        by_id = {c["case_id"]: c for c in cases}
        missing = [cid for cid in case_ids if cid not in by_id]
        if missing:
            raise FileNotFoundError(f"golden case(s) not on file for {project_id} (scope={scope}): {missing}")
        cases = [by_id[cid] for cid in case_ids]

    triples: list[tuple[dict, Path, Evaluator]] = []
    worktrees: list[Path] = []
    try:
        for case in cases:
            label = f"replay-{uuid4().hex[:8]}"
            worktree_path = git_ops.create_readonly_worktree(
                base_dir, project_id, label, ref=case["source_commit"]
            )
            worktrees.append(worktree_path)
            triples.append((case, worktree_path, evaluator))
        return score_cases(triples)
    finally:
        if cleanup:
            for wt in worktrees:
                try:
                    git_ops.run_git(["worktree", "remove", "--force", str(wt)], cwd=workspace_path)
                except Exception:
                    pass  # best-effort -- a replay worktree left behind on a
                           # cleanup failure is scratch, not a correctness issue
