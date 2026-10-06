"""
Scenario 16: the evaluation-policy calibration loop's core plumbing --
golden_runner.replay_golden_set (shadow-mode replay against a frozen set,
via a real git project + fake evaluator, no LLM/API credentials, no
network call), policy.py's store (build/write/list/retrieve/promote), and
reasoning_agree's independent-axis behavior (review.record_review ->
golden.capture_run_golden_from_review's refusal). calibration_diff.py's
own per-case gating logic is exercised directly too, reusing the same
fake reports scenario 11 and this scenario's own golden_runner coverage
produce, rather than re-deriving a second synthetic example.

Everything here uses a canned/fake evaluator callable -- the same
`(worktree_path) -> list[finding-dict]` shape scenarios 1, 2, 3, 10 & 11
already use -- standing in for evaluation_runner.run_promptfoo_eval (the
real judge). No ANTHROPIC_API_KEY, no promptfoo, no network call.

Covers, for real:

  [1] golden_runner.replay_golden_set against a real git project: a
      golden case's source_commit is actually checked out into a
      disposable worktree, scored with the fake evaluator, and the
      worktree is removed afterward (cleanup=True, the default) -- not
      just "the function returns a dict."
  [2] verdict_agree is per-criterion-correct against a hand-computed
      expectation, for both an agreeing and a disagreeing criterion.
  [3] case_ids scoping replays only the named cases; an unknown case_id
      raises FileNotFoundError naming it.
  [4] A project with zero golden cases on file returns a clean empty
      report (score_cases([])'s own shape), not an error.
  [5] policy.py: build_entry's validation (golden_example needs
      acceptance_criterion_id + human_verdict; lesson needs statement +
      applies_to), write_entry's project/global storage split, list_
      entries' scope filtering, retrieve_policy's per-criterion/
      classification matching (golden_example on exact criterion id,
      lesson via its own applies_to filter), and promote_entry copying a
      project entry to global scope without touching the original.
  [6] reasoning_agree as a genuinely independent axis: review.
      record_review accepts/stores it; golden.capture_run_golden_from_
      review passes a verdict-agree/reasoning-agree review through
      untouched, but refuses (GoldenCaptureReasoningMismatch) a verdict-
      agree/reasoning-DISAGREE review outright -- and a disagreeing
      verdict with reasoning_agree=None still passes through (the field
      doesn't block anything except the one specific combination it
      exists to catch).
  [7] calibration_diff.compute_calibration_diff on two golden_runner-
      shaped reports: correctly classifies regressed/fixed/unchanged
      per (case_id, criterion), and the accept/reject gate (accepted ==
      no regressions AND at least one fix) matches by hand -- including
      the case an aggregate-kappa-only gate would miss (kappa flat
      across a before/after pair that actually contains one regression).

Run:  python -m outer_loop.scenarios.scenario_16_evaluation_policy_calibration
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


def _canned_evaluator(findings: list[dict]) -> Callable[[Path], list[dict]]:
    def _evaluate(_worktree_path: Path) -> list[dict]:
        return findings

    return _evaluate


def _write_golden_case(workspace_path: Path, *, case_id: str, criterion: str, golden_pass: bool, content: str) -> dict:
    """Commits one real file to the project's master (so the resulting
    commit sha is a real, checkoutable ref), then writes+commits a
    GoldenCase pointing at it -- real git plumbing throughout, not a
    fabricated source_commit string."""
    commit_sha = git_ops.write_and_commit_outer_loop_files(
        workspace_path, {f"scratch/{case_id}.txt": content}, message=f"outer-loop: scratch commit for {case_id}",
    )
    case = golden_mod.capture_golden_case(
        case_id=case_id, source_commit=commit_sha,
        task_spec={"task_spec_id": "synthetic", "acceptance_criteria": [{"id": criterion, "persona_id": "p", "statement": "s", "classification": "structural"}]},
        findings=[{"acceptance_criterion_id": criterion, "pass": golden_pass, "reason": "golden answer"}],
    )
    git_ops.write_and_commit_outer_loop_files(
        workspace_path, {f"{golden_mod.GOLDEN_SUBDIR}/{case_id}.json": git_ops.dump_json(case)},
        message=f"outer-loop: capture golden case {case_id}",
    )
    return case


def main() -> int:
    print(f"\n{'=' * 72}\nEvaluation-policy calibration loop: golden_runner + policy + reasoning_agree + calibration_diff\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario16-"))
    try:
        base_dir = tmp / "home"
        project_id = "scenario16-proj"
        workspace_path = git_ops.init_project(base_dir, project_id)

        print("[4] replay_golden_set with zero golden cases on file -> clean empty report, not an error ...")
        empty_report = golden_runner_mod.replay_golden_set(base_dir, project_id, _canned_evaluator([]))
        if (empty_report["agreed"], empty_report["total"], empty_report["cases"]) != (0, 0, []):
            print(f"    FAIL: expected a clean empty report, got {empty_report}")
            return 1
        print("    ok: no golden cases -> agreed=0/total=0/cases=[], no error")

        print("[1]+[2] replay_golden_set against a real project: one agreeing case, one disagreeing case ...")
        case_agree = _write_golden_case(
            workspace_path, case_id="golden-16-agree", criterion="ac-1", golden_pass=True, content="agree case content",
        )
        case_disagree = _write_golden_case(
            workspace_path, case_id="golden-16-disagree", criterion="ac-1", golden_pass=True, content="disagree case content",
        )

        def _evaluator(worktree_path: Path) -> list[dict]:
            # Reads back which scratch file is actually present in the
            # checked-out worktree -- proves replay really checked out
            # that case's own source_commit, not some other case's or
            # master's current HEAD, not just a stub that ignores the arg.
            # write_and_commit_outer_loop_files always writes under
            # .outer_loop/ -- see git_ops.py's module docstring. The
            # disagree case's own source_commit is chronologically later
            # than the agree case's (each _write_golden_case call adds a
            # new commit on master), so its worktree also contains the
            # agree case's earlier scratch file -- check the more
            # specific (later) file first.
            scratch_dir = worktree_path / git_ops.OUTER_LOOP_DIR / "scratch"
            if (scratch_dir / "golden-16-disagree.txt").exists():
                return [{"acceptance_criterion_id": "ac-1", "pass": False, "reason": "candidate disagrees"}]
            if (scratch_dir / "golden-16-agree.txt").exists():
                return [{"acceptance_criterion_id": "ac-1", "pass": True, "reason": "candidate agrees"}]
            raise AssertionError(f"worktree {worktree_path} has neither case's own scratch file -- wrong ref checked out")

        worktrees_before = set((base_dir / "worktrees" / project_id).iterdir()) if (base_dir / "worktrees" / project_id).exists() else set()
        report = golden_runner_mod.replay_golden_set(base_dir, project_id, _evaluator)
        worktrees_after = set((base_dir / "worktrees" / project_id).iterdir()) if (base_dir / "worktrees" / project_id).exists() else set()
        if worktrees_after != worktrees_before:
            print(f"    FAIL: expected every replay worktree to be cleaned up (cleanup=True default), left behind: {worktrees_after - worktrees_before}")
            return 1
        print("    ok: replay worktrees are created per-case (proven by the evaluator reading back case-specific content) and removed afterward")

        by_case = {c["case_id"]: c for c in report["cases"]}
        if by_case["golden-16-agree"]["per_criterion"][0]["verdict_agree"] is not True:
            print(f"    FAIL: expected golden-16-agree to verdict_agree=True, got {by_case['golden-16-agree']}")
            return 1
        if by_case["golden-16-disagree"]["per_criterion"][0]["verdict_agree"] is not False:
            print(f"    FAIL: expected golden-16-disagree to verdict_agree=False, got {by_case['golden-16-disagree']}")
            return 1
        if (report["agreed"], report["total"]) != (1, 2):
            print(f"    FAIL: expected 1/2 aggregate agreement, got {report['agreed']}/{report['total']}")
            return 1
        print("    ok: per-criterion verdict_agree is correct for both the agreeing and disagreeing case")

        print("[3] case_ids scoping: replay only one named case; an unknown case_id raises FileNotFoundError ...")
        scoped = golden_runner_mod.replay_golden_set(base_dir, project_id, _evaluator, case_ids=["golden-16-agree"])
        if [c["case_id"] for c in scoped["cases"]] != ["golden-16-agree"]:
            print(f"    FAIL: expected only golden-16-agree replayed, got {[c['case_id'] for c in scoped['cases']]}")
            return 1
        try:
            golden_runner_mod.replay_golden_set(base_dir, project_id, _evaluator, case_ids=["golden-16-does-not-exist"])
            print("    FAIL: expected FileNotFoundError for an unknown case_id")
            return 1
        except FileNotFoundError as exc:
            if "golden-16-does-not-exist" not in str(exc):
                print(f"    FAIL: expected the unknown case_id named in the error, got: {exc}")
                return 1
        print("    ok: case_ids scopes the replay; an unknown id raises FileNotFoundError naming it")

        print("[5] policy.py: validation, project/global storage split, list/retrieve scoping, promote_entry ...")
        try:
            policy_mod.build_entry(entry_type="golden_example", project_id=project_id)
            print("    FAIL: expected InvalidPolicyEntry for a golden_example with no acceptance_criterion_id/human_verdict")
            return 1
        except policy_mod.InvalidPolicyEntry:
            pass
        try:
            policy_mod.build_entry(entry_type="lesson", project_id=project_id, statement="a lesson")
            print("    FAIL: expected InvalidPolicyEntry for a lesson with no applies_to")
            return 1
        except policy_mod.InvalidPolicyEntry:
            pass
        print("    ok: build_entry refuses an incomplete golden_example and an incomplete lesson")

        project_entry = policy_mod.build_entry(
            entry_type="golden_example", project_id=project_id, acceptance_criterion_id="ac-1",
            criterion_classification="structural", human_verdict={"pass": True, "reason": "human-confirmed"},
            judge_verdict={"pass": True},
        )
        project_path = policy_mod.write_entry(base_dir, project_entry)
        if not project_path.exists() or ".outer_loop" not in project_path.parts:
            print(f"    FAIL: expected a project-scoped entry written under .outer_loop/, got {project_path}")
            return 1

        lesson_entry = policy_mod.build_entry(
            entry_type="lesson", scope="global", statement="stylistic criteria should weigh consistency over novelty",
            applies_to={"classification": ["stylistic"]},
        )
        global_path = policy_mod.write_entry(base_dir, lesson_entry)
        if ".outer_loop" in global_path.parts or "workspace" in global_path.parts:
            print(f"    FAIL: expected a global entry written OUTSIDE workspace/.outer_loop (not git-backed), got {global_path}")
            return 1
        print("    ok: project-scoped entry lands under workspace/.../.outer_loop/evaluation_policy/; global entry lands outside it")

        all_entries = policy_mod.list_entries(base_dir, project_id)
        if {e["entry_id"] for e in all_entries} != {project_entry["entry_id"], lesson_entry["entry_id"]}:
            print(f"    FAIL: expected list_entries() to return both the project and global entry, got {[e['entry_id'] for e in all_entries]}")
            return 1
        project_only = policy_mod.list_entries(base_dir, project_id, scope="project")
        if [e["entry_id"] for e in project_only] != [project_entry["entry_id"]]:
            print(f"    FAIL: expected scope='project' to return only the project entry, got {[e['entry_id'] for e in project_only]}")
            return 1
        print("    ok: list_entries() combines both scopes by default, and scope= narrows correctly")

        by_criterion = policy_mod.retrieve_policy(base_dir, project_id, acceptance_criterion_id="ac-1")
        if [e["entry_id"] for e in by_criterion] != [project_entry["entry_id"]]:
            print(f"    FAIL: expected retrieve_policy(criterion='ac-1') to return only the golden_example, got {[e['entry_id'] for e in by_criterion]}")
            return 1
        by_classification = policy_mod.retrieve_policy(base_dir, project_id, classification="stylistic")
        if [e["entry_id"] for e in by_classification] != [lesson_entry["entry_id"]]:
            print(f"    FAIL: expected retrieve_policy(classification='stylistic') to return only the lesson, got {[e['entry_id'] for e in by_classification]}")
            return 1
        by_neither = policy_mod.retrieve_policy(base_dir, project_id, acceptance_criterion_id="ac-99")
        if by_neither != []:
            print(f"    FAIL: expected no matches for an unrelated criterion, got {by_neither}")
            return 1
        try:
            policy_mod.retrieve_policy(base_dir, project_id)
            print("    FAIL: expected ValueError when neither criterion nor classification is given")
            return 1
        except ValueError:
            pass
        print("    ok: retrieve_policy matches a golden_example on exact criterion id, a lesson via applies_to, and refuses an unscoped call")

        promoted = policy_mod.promote_entry(base_dir, project_id, project_entry["entry_id"])
        if promoted["scope"] != "global" or promoted["project_id"] is not None or promoted["promoted_from"] != {"project_id": project_id, "entry_id": project_entry["entry_id"]}:
            print(f"    FAIL: expected a promoted entry with scope=global, project_id=None, promoted_from recorded, got {promoted}")
            return 1
        still_on_file = policy_mod.list_entries(base_dir, project_id, scope="project")
        if project_entry["entry_id"] not in {e["entry_id"] for e in still_on_file}:
            print("    FAIL: expected the original project-scoped entry to remain on file after promotion")
            return 1
        print("    ok: promote_entry copies to global scope (new entry_id, promoted_from recorded) without touching the original")

        print("[6] reasoning_agree: an independent axis, only blocks the verdict-agree/reasoning-disagree combination ...")
        run_worktree, _branch = git_ops.create_run(base_dir, project_id, 1)
        git_ops.write_and_commit_outer_loop_files(
            run_worktree, {"task_spec.json": git_ops.dump_json({"task_spec_id": "ts-1", "acceptance_criteria": [{"id": "ac-1", "persona_id": "p", "statement": "s", "classification": "structural"}]})},
            message="outer-loop: seed task_spec",
        )
        task_spec = {"task_spec_id": "ts-1", "acceptance_criteria": [{"id": "ac-1", "persona_id": "p", "statement": "s", "classification": "structural"}]}
        finding = {"acceptance_criterion_id": "ac-1", "pass": True, "reason": "judge: passes"}

        review_clean_agree = review_mod.record_review(
            run_worktree, scope="run", scope_id="run-1", acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reasoning_agree=True, reviewer="hendra",
        )
        record_clean = golden_mod.capture_run_golden_from_review(
            case_id="golden-16-reasoning-clean", source_commit="deadbeef", task_spec=task_spec, review=review_clean_agree, finding=finding,
        )
        if record_clean["reasoning_agree"] is not True:
            print(f"    FAIL: expected reasoning_agree=True to pass through into the captured record, got {record_clean}")
            return 1

        review_mismatch = review_mod.record_review(
            run_worktree, scope="run", scope_id="run-1", acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reasoning_agree=False, reviewer="hendra",
        )
        try:
            golden_mod.capture_run_golden_from_review(
                case_id="golden-16-reasoning-mismatch", source_commit="deadbeef", task_spec=task_spec, review=review_mismatch, finding=finding,
            )
            print("    FAIL: expected GoldenCaptureReasoningMismatch for a verdict-agree/reasoning-disagree review")
            return 1
        except golden_mod.GoldenCaptureReasoningMismatch:
            pass
        # Also the explicit base-class contract existing callers (cli.py,
        # mcp_server.py) rely on: catching GoldenCaptureNotEligible alone
        # must also catch this.
        try:
            golden_mod.capture_run_golden_from_review(
                case_id="golden-16-reasoning-mismatch-2", source_commit="deadbeef", task_spec=task_spec, review=review_mismatch, finding=finding,
            )
        except golden_mod.GoldenCaptureNotEligible:
            pass
        else:
            print("    FAIL: expected the mismatch to also be catchable as GoldenCaptureNotEligible (its base class)")
            return 1

        review_disagree_no_opinion = review_mod.record_review(
            run_worktree, scope="run", scope_id="run-1", acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=False, verdict="disagree", reviewer="hendra",
        )
        record_disagree = golden_mod.capture_run_golden_from_review(
            case_id="golden-16-reasoning-disagree", source_commit="deadbeef", task_spec=task_spec, review=review_disagree_no_opinion, finding=finding,
        )
        if record_disagree["reasoning_agree"] is not None:
            print(f"    FAIL: expected reasoning_agree=None (no opinion recorded) to pass through untouched, got {record_disagree}")
            return 1
        print("    ok: reasoning_agree=True passes through; reasoning_agree=False on an agreeing verdict is refused "
              "(and catchable via either exception class); a disagreeing verdict with no reasoning opinion is unaffected")

        print("[7] calibration_diff.compute_calibration_diff: regressed/fixed/unchanged classification + accept/reject gate ...")
        before_report = {
            "cases": [
                {"case_id": "c1", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": True, "golden_pass": True, "candidate_pass": True}]},
                {"case_id": "c2", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": False, "golden_pass": True, "candidate_pass": False}]},
                {"case_id": "c3", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": True, "golden_pass": False, "candidate_pass": False}]},
            ],
            "kappa": 0.0,
        }
        # "after": c2 fixed (now agrees), c3 regressed (now disagrees) --
        # cancel out in an aggregate (kappa stays 0.000), but a per-case
        # gate must still reject this, since c3 is a real regression.
        after_report_bad = {
            "cases": [
                {"case_id": "c1", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": True, "golden_pass": True, "candidate_pass": True}]},
                {"case_id": "c2", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": True, "golden_pass": True, "candidate_pass": True}]},
                {"case_id": "c3", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": False, "golden_pass": False, "candidate_pass": True}]},
            ],
            "kappa": 0.0,
        }
        diff_bad = calibration_diff_mod.compute_calibration_diff(before_report, after_report_bad)
        if diff_bad["accepted"] is not False:
            print(f"    FAIL: expected a per-case regression to be REJECTED even with flat aggregate kappa, got accepted={diff_bad['accepted']}")
            return 1
        if [r["case_id"] for r in diff_bad["regressed"]] != ["c3"] or [f["case_id"] for f in diff_bad["fixed"]] != ["c2"]:
            print(f"    FAIL: expected regressed=[c3], fixed=[c2], got regressed={diff_bad['regressed']}, fixed={diff_bad['fixed']}")
            return 1
        print("    ok: per-case gate correctly REJECTS a change where kappa stayed flat but one case silently regressed")

        # "after": only c2 fixed, nothing regressed -> accept.
        after_report_good = {
            "cases": [
                {"case_id": "c1", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": True, "golden_pass": True, "candidate_pass": True}]},
                {"case_id": "c2", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": True, "golden_pass": True, "candidate_pass": True}]},
                {"case_id": "c3", "per_criterion": [{"acceptance_criterion_id": "ac-1", "verdict_agree": True, "golden_pass": False, "candidate_pass": False}]},
            ],
            "kappa": 1.0,
        }
        diff_good = calibration_diff_mod.compute_calibration_diff(before_report, after_report_good)
        if diff_good["accepted"] is not True or diff_good["regressed"] != []:
            print(f"    FAIL: expected a clean fix with no regressions to be ACCEPTED, got {diff_good}")
            return 1
        print("    ok: a fix with zero regressions is correctly ACCEPTED")

        print("PASS: evaluation-policy calibration loop (golden_runner + policy + reasoning_agree + calibration_diff)")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
