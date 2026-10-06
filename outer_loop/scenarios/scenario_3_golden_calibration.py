"""
Scenario 3: golden-run calibration scaffold -- exercises _golden.py's
scorer directly against synthetic, hand-crafted cases rather than a real
graph run. Complementary to scenarios 1 & 2, not a replacement for them:
those two prove the capture/score plumbing is wired correctly end to end
against a real run's own output (see _harness.py's step [10]), but they
can only ever produce trivial 100%-agreement cases, because the "golden
answer" they capture is the same deterministic judge that graded the run
in the first place -- there's no real disagreement to detect.

This scenario is the other half: it builds cases where the golden answer
and the candidate evaluator deliberately differ, so the scorer's
disagreement-reporting and aggregate-agreement math actually get
exercised, not just its happy path. It needs no git worktree, no
LangGraph, no LLM call, and no ANTHROPIC_API_KEY -- purely synthetic data
and canned evaluator functions, exactly as much "outer loop" machinery as
the question actually requires. See outer-loop-blueprint-v8.html §6.3.

Run:  python -m outer_loop.scenarios.scenario_3_golden_calibration

Three cases, deliberately covering different ground:
  - "agree": golden and candidate agree on a pass. The baseline.
  - "false-negative": the candidate evaluator wrongly fails a criterion a
    human says is actually fine -- pure evaluator-trust signal, no
    product-gap implication (blueprint §7.2's false-negative direction).
  - "mixed": three criteria -- an agreed pass, an agreed fail (agreement
    on a *fail* verdict matters too, not just passes), and a false
    positive where the candidate wrongly passes something a human found
    a real gap in (§7.2's other correction direction).

Expected aggregate: 3 of 5 criteria agree (60%) -- asserted explicitly
below, not just "did it crash," since the point of this scenario is
proving the scorer's arithmetic and per-criterion diffing are correct
against a hand-computed answer.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path
from typing import Callable

from . import _golden


def _canned_evaluator(findings: list[dict]) -> Callable[[Path], list[dict]]:
    """A fake evaluator that ignores worktree_path entirely and returns a
    fixed set of findings -- standing in for a real (or fake-but-file-
    reading, as in scenarios 1 & 2) evaluator when the point is testing
    the scorer, not the evaluator."""

    def _evaluate(_worktree_path: Path) -> list[dict]:
        return findings

    return _evaluate


def _task_spec(criteria_ids: list[str]) -> dict:
    return {
        "task_spec_id": "synthetic",
        "acceptance_criteria": [
            {
                "id": cid,
                "persona_id": "persona-synthetic",
                "statement": f"synthetic criterion {cid}",
                "classification": "structural",
            }
            for cid in criteria_ids
        ],
    }


def main() -> int:
    print(f"\n{'=' * 72}\nGolden-run calibration scaffold (synthetic, scorer-only)\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario3-"))
    try:
        print("[1] case 'agree' -- golden and candidate both pass ac-1 ...")
        case_agree = _golden.capture_golden_case(
            case_id="golden-synthetic-agree",
            source_commit="deadbeef1",
            task_spec=_task_spec(["ac-1"]),
            findings=[{"acceptance_criterion_id": "ac-1", "pass": True, "reason": "candidate: passes"}],
        )
        evaluator_agree = _canned_evaluator(
            [{"acceptance_criterion_id": "ac-1", "pass": True, "reason": "candidate: passes"}]
        )

        print("[2] case 'false-negative' -- candidate wrongly fails ac-1, human corrects it to pass ...")
        case_false_negative = _golden.capture_golden_case(
            case_id="golden-synthetic-false-negative",
            source_commit="deadbeef2",
            task_spec=_task_spec(["ac-1"]),
            findings=[{"acceptance_criterion_id": "ac-1", "pass": False, "reason": "candidate: appears to fail"}],
            corrections={"ac-1": (True, "human corrected: evaluator misread the file, this actually passes")},
        )
        evaluator_false_negative = _canned_evaluator(
            [{"acceptance_criterion_id": "ac-1", "pass": False, "reason": "candidate: appears to fail"}]
        )

        print("[3] case 'mixed' -- agreed pass (ac-1), agreed fail (ac-2), false positive (ac-3) ...")
        case_mixed = _golden.capture_golden_case(
            case_id="golden-synthetic-mixed",
            source_commit="deadbeef3",
            task_spec=_task_spec(["ac-1", "ac-2", "ac-3"]),
            findings=[
                {"acceptance_criterion_id": "ac-1", "pass": True, "reason": "candidate: passes"},
                {"acceptance_criterion_id": "ac-2", "pass": False, "reason": "candidate: fails"},
                {"acceptance_criterion_id": "ac-3", "pass": True, "reason": "candidate: appears to pass"},
            ],
            corrections={
                "ac-3": (False, "human corrected: found a real gap the evaluator missed (false positive)"),
            },
        )
        evaluator_mixed = _canned_evaluator(
            [
                {"acceptance_criterion_id": "ac-1", "pass": True, "reason": "candidate: passes"},
                {"acceptance_criterion_id": "ac-2", "pass": False, "reason": "candidate: fails"},
                {"acceptance_criterion_id": "ac-3", "pass": True, "reason": "candidate: appears to pass"},
            ]
        )

        print("[4] scoring all three cases in one aggregate pass ...")
        report = _golden.score_golden_cases(
            [
                (case_agree, tmp, evaluator_agree),
                (case_false_negative, tmp, evaluator_false_negative),
                (case_mixed, tmp, evaluator_mixed),
            ]
        )
        _golden.print_score_report(report, label="scenario 3 aggregate")

        expected_agreed, expected_total = 3, 5
        if (report["agreed"], report["total"]) != (expected_agreed, expected_total):
            print(f"    FAIL: expected {expected_agreed}/{expected_total} agreement, got {report['agreed']}/{report['total']}")
            return 1
        print(f"    ok: aggregate agreement {report['agreed']}/{report['total']} matches the hand-computed expectation")

        # Both disagreements happen to land on criteria that also appear
        # elsewhere as agreements ("ac-1" agrees in case 'agree' but
        # disagrees in case 'false-negative') -- disambiguate by case_id.
        disagreement_pairs = {
            (case["case_id"], c["acceptance_criterion_id"])
            for case in report["cases"]
            for c in case["per_criterion"]
            if not c["verdict_agree"]
        }
        expected_pairs = {("golden-synthetic-false-negative", "ac-1"), ("golden-synthetic-mixed", "ac-3")}
        if disagreement_pairs != expected_pairs:
            print(f"    FAIL: expected disagreements on {expected_pairs}, got {disagreement_pairs}")
            return 1
        print(
            "    ok: both correction directions from blueprint §7.2 are representable and correctly "
            "flagged -- a false negative (case 'false-negative') and a false positive (case 'mixed'/ac-3)"
        )

        print("PASS: golden-run calibration scaffold")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
