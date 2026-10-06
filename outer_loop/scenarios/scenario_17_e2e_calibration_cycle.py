"""
Scenario 17: end-to-end evaluation-policy calibration cycle -- the full
loop the diagram/plan this was all built from describes, run start to
finish against a real git project, with a fake evaluator standing in for
the real judge (evaluation_runner.run_promptfoo_eval) exactly as
scenarios 1, 2, 3, 10, 11 & 16 already do. No ANTHROPIC_API_KEY, no
promptfoo, no network call -- this is the "a unit test that uses a fake
LLM is fine" shape, applied to the whole cycle rather than one module at
a time.

The story, in order -- each step is the same call a real operator (human
or MCP client) would make, not a shortcut:

  1. Two north-star audit findings come back from a real audit run, one
     the judge got wrong (a false negative a human will correct) and one
     it got right.
  2. A human reviews both findings (review.record_review, same call
     `findings review-audit` itself makes) -- the wrong one is
     disagree/corrected; the right one is agree/reasoning_agree=True.
     A third, SEPARATE finding is reviewed as agree/reasoning_agree=False
     -- right verdict, wrong reasoning -- to prove it's kept OUT of the
     golden set and instead becomes the seed for a policy lesson.
  3. Both legitimate reviews are captured as golden cases
     (golden.capture_northstar_golden_from_review +
     write_golden_from_review, same calls golden_capture_from_review_*
     makes) -- attempting to capture the reasoning-mismatch one instead
     raises GoldenCaptureReasoningMismatch, proving the refusal is wired
     all the way through this path, not just at the unit level.
  4. The false-negative disagreement is distilled into a project-scoped
     "lesson" policy entry (policy.build_entry + write_entry) -- the kind
     of thing a human (or an LLM analyst, per the earlier design
     discussion) would write after noticing a pattern in review data.
  5. BEFORE: golden_runner.replay_golden_set against the frozen two-case
     set, using an evaluator that reproduces the judge's original
     mistake -- proves low agreement (1/2), establishing the baseline a
     real calibration cycle would start from.
  6. retrieve_policy actually surfaces the lesson for the affected
     criterion/classification -- proving the lesson built in step 4 is
     reachable the same way a real audit prompt would reach it, not just
     sitting unused on disk.
  7. AFTER: replay_golden_set again with an evaluator that now encodes
     the lesson's correction -- full agreement (2/2).
  8. calibration_diff.compute_calibration_diff(before, after) -- the gate
     ACCEPTS (one fix, zero regressions), proving the whole chain (review
     -> golden capture -> policy entry -> replay -> diff/gate) produces
     the right accept/reject decision end to end, not just that each
     piece works in isolation (scenario 16 already proved that; this
     proves they compose).
  9. A negative control: compute_calibration_diff on the SAME before
     report against itself regresses nothing and fixes nothing -> gate
     REJECTS (no fix means no reason to accept a no-op "change").

Run:  python -m outer_loop.scenarios.scenario_17_e2e_calibration_cycle
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path
from typing import Callable

from .. import calibration_diff as calibration_diff_mod
from .. import git_ops
from .. import golden as golden_mod
from .. import golden_runner as golden_runner_mod
from .. import policy as policy_mod
from .. import review as review_mod


def main() -> int:
    print(f"\n{'=' * 72}\nE2E evaluation-policy calibration cycle (fake evaluator, real git project)\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario17-"))
    try:
        base_dir = tmp / "home"
        project_id = "scenario17-proj"
        workspace_path = git_ops.init_project(base_dir, project_id)

        north_star = {
            "north_star": {
                "acceptance_criteria": [
                    {"id": "ac-tone", "statement": "copy reads warm, not clinical", "classification": "stylistic"},
                    {"id": "ac-export", "statement": "CSV export matches the on-screen table", "classification": "structural"},
                    {"id": "ac-empty-state", "statement": "empty list shows helpful guidance, not a blank screen", "classification": "stylistic"},
                ],
            }
        }
        audit_id = "audit-17-1"
        findings = [
            {"acceptance_criterion_id": "ac-tone", "pass": False, "reason": "judge: reads as clinical, fails"},
            {"acceptance_criterion_id": "ac-export", "pass": True, "reason": "judge: export matches, passes"},
            {"acceptance_criterion_id": "ac-empty-state", "pass": True, "reason": "judge: shows guidance, passes"},
        ]
        commit_sha = git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {
                "north_star.json": git_ops.dump_json(north_star),
                f"audits/{audit_id}/findings.json": git_ops.dump_json(findings),
            },
            message=f"outer-loop: north-star audit {audit_id}",
        )

        print("[1]+[2] a real audit's findings, reviewed by a human -- one correction, one clean agreement, one reasoning mismatch ...")
        # ac-tone: judge said fail, human says it actually passes --
        # a real disagreement, the thing a lesson should come from.
        review_tone = review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-tone",
            commit_sha=commit_sha, human_pass=True, verdict="disagree", reviewer="hendra",
            note="reads fine to me -- the judge is over-indexing on short sentences as 'clinical'",
        )
        # ac-export: judge got it right, human agrees on both verdict and
        # reasoning -- a clean case to freeze as a golden example.
        review_export = review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-export",
            commit_sha=commit_sha, human_pass=True, verdict="agree", reasoning_agree=True, reviewer="hendra",
        )
        # ac-empty-state: judge got the VERDICT right but for a reason
        # the human doesn't actually endorse -- must be kept out of the
        # golden set (see golden.GoldenCaptureReasoningMismatch).
        review_empty_state = review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-empty-state",
            commit_sha=commit_sha, human_pass=True, verdict="agree", reasoning_agree=False, reviewer="hendra",
            note="it passes, but the judge credited a generic placeholder image, not the actual guidance text",
        )
        print("    ok: three reviews recorded -- a correction, a clean agreement, and a verdict-agree/reasoning-disagree case")

        print("[3] capturing golden cases from review: two succeed, the reasoning-mismatch one is refused ...")
        crit_tone = north_star["north_star"]["acceptance_criteria"][0]
        crit_export = north_star["north_star"]["acceptance_criteria"][1]
        crit_empty_state = north_star["north_star"]["acceptance_criteria"][2]

        record_tone = golden_mod.capture_northstar_golden_from_review(
            case_id="golden-17-tone", source_commit=commit_sha, audit_id=audit_id, criterion=crit_tone,
            review=review_tone, finding=findings[0],
        )
        golden_tone, _ = golden_mod.write_golden_from_review(base_dir, project_id, scope="audit", golden_record=record_tone)

        record_export = golden_mod.capture_northstar_golden_from_review(
            case_id="golden-17-export", source_commit=commit_sha, audit_id=audit_id, criterion=crit_export,
            review=review_export, finding=findings[1],
        )
        golden_export, _ = golden_mod.write_golden_from_review(base_dir, project_id, scope="audit", golden_record=record_export)

        try:
            golden_mod.capture_northstar_golden_from_review(
                case_id="golden-17-empty-state", source_commit=commit_sha, audit_id=audit_id, criterion=crit_empty_state,
                review=review_empty_state, finding=findings[2],
            )
            print("    FAIL: expected the reasoning-mismatch review to be refused, not captured")
            return 1
        except golden_mod.GoldenCaptureReasoningMismatch:
            pass
        on_file = golden_mod.list_golden_cases(base_dir, project_id, scope="audit")
        if {c["case_id"] for c in on_file} != {"golden-17-tone", "golden-17-export"}:
            print(f"    FAIL: expected exactly the two legitimate cases on file, got {[c['case_id'] for c in on_file]}")
            return 1
        print("    ok: the correction and the clean agreement are captured; the reasoning-mismatch case is refused and absent from golden/northstar/")

        print("[4] distilling the ac-tone correction into a project-scoped policy lesson ...")
        lesson = policy_mod.build_entry(
            entry_type="lesson", project_id=project_id,
            statement="don't fail 'tone' criteria purely for short/direct sentences -- that's not the same as clinical",
            applies_to={"classification": ["stylistic"]},
            derived_from=[review_tone["review_id"]],
        )
        policy_mod.write_entry(base_dir, lesson)
        print(f"    ok: lesson {lesson['entry_id']!r} written, derived_from={lesson['derived_from']}")

        print("[5] BEFORE: replay against the frozen two-case set with the judge's original (uncorrected) behavior ...")

        def _evaluator_before(worktree_path: Path) -> list[dict]:
            # Reproduces the original judge mistake on ac-tone (still
            # fails it), and the original correct call on ac-export.
            return [
                {"acceptance_criterion_id": "ac-tone", "pass": False, "reason": "reads as clinical, fails"},
                {"acceptance_criterion_id": "ac-export", "pass": True, "reason": "export matches, passes"},
            ]

        before_report = golden_runner_mod.replay_golden_set(base_dir, project_id, _evaluator_before, scope="audit")
        if (before_report["agreed"], before_report["total"]) != (1, 2):
            print(f"    FAIL: expected a 1/2 baseline (the uncorrected judge still fails ac-tone), got {before_report['agreed']}/{before_report['total']}")
            return 1
        print(f"    ok: baseline agreement {before_report['agreed']}/{before_report['total']} -- the uncorrected judge still disagrees with the human on ac-tone")

        print("[6] retrieve_policy actually surfaces the new lesson for ac-tone's classification ...")
        retrieved = policy_mod.retrieve_policy(base_dir, project_id, acceptance_criterion_id="ac-tone", classification="stylistic")
        if lesson["entry_id"] not in {e["entry_id"] for e in retrieved}:
            print(f"    FAIL: expected the lesson to be retrievable for ac-tone/stylistic, got {retrieved}")
            return 1
        print("    ok: the lesson built in step 4 is reachable via retrieve_policy, the same call a real audit prompt would make")

        print("[7] AFTER: replay again with an evaluator that now encodes the lesson's correction ...")

        def _evaluator_after(worktree_path: Path) -> list[dict]:
            # Simulates a judge that's been calibrated with the new
            # lesson in its retrieved policy context -- now agrees ac-tone
            # passes, same as before on ac-export.
            return [
                {"acceptance_criterion_id": "ac-tone", "pass": True, "reason": "direct phrasing, but not clinical -- passes"},
                {"acceptance_criterion_id": "ac-export", "pass": True, "reason": "export matches, passes"},
            ]

        after_report = golden_runner_mod.replay_golden_set(base_dir, project_id, _evaluator_after, scope="audit")
        if (after_report["agreed"], after_report["total"]) != (2, 2):
            print(f"    FAIL: expected full 2/2 agreement after the calibrated evaluator, got {after_report['agreed']}/{after_report['total']}")
            return 1
        print(f"    ok: post-calibration agreement {after_report['agreed']}/{after_report['total']}")

        print("[8] calibration_diff: the gate ACCEPTS this change (one fix, zero regressions) ...")
        diff = calibration_diff_mod.compute_calibration_diff(before_report, after_report)
        if diff["accepted"] is not True:
            print(f"    FAIL: expected this change to be ACCEPTED, got {diff}")
            return 1
        if [f["case_id"] for f in diff["fixed"]] != ["golden-17-tone"] or diff["regressed"] != []:
            print(f"    FAIL: expected fixed=[golden-17-tone], regressed=[], got fixed={diff['fixed']}, regressed={diff['regressed']}")
            return 1
        calibration_diff_mod.print_diff_report(diff, label="scenario 17 e2e")
        print("    ok: review -> golden capture -> policy lesson -> replay -> diff/gate composes end to end into the correct ACCEPT")

        print("[9] negative control: diffing the before report against itself fixes nothing -> gate REJECTS ...")
        noop_diff = calibration_diff_mod.compute_calibration_diff(before_report, before_report)
        if noop_diff["accepted"] is not False:
            print(f"    FAIL: expected a no-op diff (nothing fixed) to be REJECTED, got {noop_diff}")
            return 1
        print("    ok: no fixes -> REJECT, even with zero regressions -- a no-op 'change' has no reason to be accepted")

        print("PASS: E2E evaluation-policy calibration cycle")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
