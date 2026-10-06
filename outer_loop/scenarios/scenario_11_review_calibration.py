"""
Scenario 11: calibration.run_review_calibration_for_audit() /
list_review_calibrations() -- the second, review-based calibration
mechanism (no LLM call, deterministic), split into never-blended
"auto"/"human" buckets by FindingReview.reviewer.

Covers, for real (no LLM/API credentials, no network call at all):

  [1] A real audit's findings.json plus five real FindingReview records
      (via review.record_review, same call `findings review-audit`
      itself makes) tally into the right overall/auto/human counts and
      agreement_score, and kappa matches kappa.cohens_kappa() computed
      independently in this scenario from the same derived
      (judge_pass, human_pass) pairs -- not just "kappa is a number".
  [2] Reviewer-kind bucketing is exactly binary and case/whitespace-
      insensitive: "auto", " Auto ", and "AUTO" all land in the "auto"
      bucket; a real name and the empty string both land in "human" --
      never a third bucket, never blended.
  [3] Scope isolation: a review recorded for a *different* audit_id, and
      a review recorded with scope="run" that happens to reuse this
      audit's id string as its scope_id, are both correctly excluded --
      this is scope=="audit" AND scope_id==audit_id, not a loose match
      on either alone.
  [4] An audit with zero recorded reviews returns count=0 in all three
      buckets, not an error -- same "absence is the third state"
      convention as an unreviewed finding itself.
  [5] list_review_calibrations() surfaces the real record, newest first,
      and is a genuinely separate list from calibration.list_cycles()
      (the real-observation mechanism) -- no cross-contamination.

Run:  python -m outer_loop.scenarios.scenario_11_review_calibration
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from .. import calibration as calibration_mod
from .. import git_ops
from .. import review as review_mod
from ..kappa import cohens_kappa


def main() -> int:
    print(f"\n{'=' * 72}\ncalibration.run_review_calibration_for_audit()\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario11-"))
    try:
        base_dir = tmp / "home"
        project_id = "scenario11-proj"
        workspace_path = git_ops.init_project(base_dir, project_id)

        print("[1]+[2] a real audit + five FindingReview records, tallied and bucketed ...")
        audit_id = "audit-1"
        findings = [
            {"acceptance_criterion_id": "ac-1", "pass": True},
            {"acceptance_criterion_id": "ac-2", "pass": False},
            {"acceptance_criterion_id": "ac-3", "pass": True},
        ]
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{audit_id}/findings.json": git_ops.dump_json(findings)},
            message=f"outer-loop: north-star audit {audit_id} -- record findings",
        )

        # "auto" bucket (reviewer-kind casing/whitespace exercised here too --
        # see [2]): 2 agree, 1 disagree.
        review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="auto",
        )
        review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-2",
            commit_sha="deadbeef", human_pass=False, verdict="agree", reviewer=" Auto ",
        )
        review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-3",
            commit_sha="deadbeef", human_pass=False, verdict="disagree", reviewer="AUTO",
        )
        # "human" bucket (a real name, and the empty default -- both land
        # here, never a third bucket): 1 agree, 1 disagree.
        review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="hendra",
        )
        review_mod.record_review(
            workspace_path, scope="audit", scope_id=audit_id, acceptance_criterion_id="ac-2",
            commit_sha="deadbeef", human_pass=True, verdict="disagree", reviewer="",
        )

        record = calibration_mod.run_review_calibration_for_audit(base_dir, project_id, audit_id)

        def _judge_pass(human_pass: bool, verdict: str) -> bool:
            return human_pass if verdict == "agree" else (not human_pass)

        auto_pairs = [(_judge_pass(True, "agree"), True), (_judge_pass(False, "agree"), False), (_judge_pass(False, "disagree"), False)]
        human_pairs = [(_judge_pass(True, "agree"), True), (_judge_pass(True, "disagree"), True)]
        expected_auto_kappa = cohens_kappa(auto_pairs)
        expected_human_kappa = cohens_kappa(human_pairs)
        expected_overall_kappa = cohens_kappa(auto_pairs + human_pairs)

        checks = [
            (record["overall"]["count"], 5, "overall count"),
            (record["overall"]["agreement_score"], 3 / 5, "overall agreement_score"),
            (record["overall"]["kappa"], expected_overall_kappa, "overall kappa"),
            (record["auto"]["count"], 3, "auto count"),
            (record["auto"]["agreement_score"], 2 / 3, "auto agreement_score"),
            (record["auto"]["kappa"], expected_auto_kappa, "auto kappa"),
            (record["human"]["count"], 2, "human count"),
            (record["human"]["agreement_score"], 1 / 2, "human agreement_score"),
            (record["human"]["kappa"], expected_human_kappa, "human kappa"),
        ]
        for actual, expected, label in checks:
            ok = (actual is None and expected is None) or (
                actual is not None and expected is not None and abs(actual - expected) < 1e-9
            )
            if not ok:
                print(f"    FAIL: {label}: expected {expected}, got {actual}")
                return 1
        print("    ok: overall/auto/human counts, agreement_score, and kappa all match hand-built expectations")
        print("    ok: 'auto'/' Auto '/'AUTO' all bucketed as auto; 'hendra'/'' both bucketed as human")

        print("[3] scope isolation: a different audit, and a same-id run-scoped review, both excluded ...")
        other_audit_id = "audit-2"
        review_mod.record_review(
            workspace_path, scope="audit", scope_id=other_audit_id, acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="auto",
        )
        review_mod.record_review(
            workspace_path, scope="run", scope_id=audit_id, acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="auto",
        )
        record_again = calibration_mod.run_review_calibration_for_audit(base_dir, project_id, audit_id)
        if record_again["overall"]["count"] != 5:
            print(f"    FAIL: expected the cross-audit and run-scoped reviews to stay excluded, got {record_again['overall']}")
            return 1
        print("    ok: only scope=='audit' AND scope_id==audit_id reviews are tallied")

        print("[4] an audit with zero reviews returns count=0 everywhere, not an error ...")
        empty_audit_id = "audit-empty"
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{empty_audit_id}/findings.json": git_ops.dump_json(findings)},
            message=f"outer-loop: north-star audit {empty_audit_id} -- record findings",
        )
        empty_record = calibration_mod.run_review_calibration_for_audit(base_dir, project_id, empty_audit_id)
        empty_bucket = {
            "count": 0, "agreement_score": None, "kappa": None,
            "reasoning_agreement_rate": None, "reasoning_count": 0,
        }
        for bucket in ("overall", "auto", "human"):
            if empty_record[bucket] != empty_bucket:
                print(f"    FAIL: expected a clean zero bucket for {bucket!r}, got {empty_record[bucket]}")
                return 1
        print("    ok: zero reviews -> count=0/None/None in every bucket")

        print("[5] list_review_calibrations() surfaces real records, newest first, separate from list_cycles() ...")
        records = calibration_mod.list_review_calibrations(base_dir, project_id)
        ids = [r["cycle_id"] for r in records]
        if ids != [empty_record["cycle_id"], record_again["cycle_id"], record["cycle_id"]]:
            print(f"    FAIL: expected all three records newest-first, got {ids}")
            return 1
        if calibration_mod.list_cycles(base_dir, project_id) != []:
            print("    FAIL: expected list_cycles() (the real-observation mechanism) to stay empty")
            return 1
        print("    ok: three real review-calibration records, newest first, list_cycles() untouched")

        print("PASS: calibration.run_review_calibration_for_audit()")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
