"""
Scenario 13: status.get_operator_score() -- the cross-project counterpart
to get_project_score's own audit_score/calibration_cycles pair, spanning
every project instead of one. No LLM/API credentials, no network call.

Covers, for real:

  [1] Two projects, each with its own mix of "auto"/"human" FindingReview
      records: the combined "overall"/"auto"/"human" split matches a
      hand-built tally across *both* projects' reviews together, and each
      project's own "projects" entry matches its own reviews alone --
      not averaged with the other project's numbers, same "side by side,
      never fused" principle get_project_score already applies one level
      down.
  [2] Only scope="audit" reviews count. A scope="run" review recorded in
      one of the two projects is excluded from every bucket, both the
      combined split and that project's own entry -- same scoping
      get_project_score/run_review_calibration_for_audit already apply.
  [3] A third project that exists (git-initialized) but has recorded no
      audit reviews at all still appears in "projects", with count=0 in
      every bucket -- not silently omitted, not an error.
  [4] A base_dir with zero projects at all returns the same all-zero/None
      shape tally_reviews([]) itself returns for an empty batch, and an
      empty "projects" list -- not an error, not a fabricated number.
  [5] This is a live rollup, not a cache: recording one more review after
      the first call changes the very next call's numbers, with no
      review_calibration/*.json record ever written for it -- confirming
      get_operator_score reads straight from FindingReview files on disk
      each time, never from calibration.run_review_calibration_for_audit's
      own persisted output.

Run:  python -m outer_loop.scenarios.scenario_13_operator_score
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from .. import calibration as calibration_mod
from .. import git_ops
from .. import review as review_mod
from .. import status as status_mod

EMPTY_BUCKET = {
    "count": 0, "agreement_score": None, "kappa": None,
    "reasoning_agreement_rate": None, "reasoning_count": 0,
}


def main() -> int:
    print(f"\n{'=' * 72}\nstatus.get_operator_score()\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario13-"))
    try:
        base_dir = tmp / "home"

        print("[4] zero projects at all -> clean all-zero/None shape, empty projects list ...")
        empty_score = status_mod.get_operator_score(base_dir)
        for bucket in ("overall", "auto", "human"):
            if empty_score[bucket] != EMPTY_BUCKET:
                print(f"    FAIL: expected a clean zero bucket for {bucket!r} with no projects on file, got {empty_score[bucket]}")
                return 1
        if empty_score["projects"] != []:
            print(f"    FAIL: expected an empty projects list, got {empty_score['projects']}")
            return 1
        print("    ok: no base_dir/workspace at all -> all-zero/None, projects=[]")

        proj_a = "scenario13-proj-a"
        proj_b = "scenario13-proj-b"
        proj_c = "scenario13-proj-c"  # exists, no reviews -- see [3]
        ws_a = git_ops.init_project(base_dir, proj_a)
        ws_b = git_ops.init_project(base_dir, proj_b)
        git_ops.init_project(base_dir, proj_c)

        print("[1]+[2] two projects, mixed auto/human reviews, plus a scope='run' decoy ...")
        # Project A: 2 auto (1 agree, 1 disagree), 1 human (agree).
        review_mod.record_review(
            ws_a, scope="audit", scope_id="audit-a1", acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="auto",
        )
        review_mod.record_review(
            ws_a, scope="audit", scope_id="audit-a1", acceptance_criterion_id="ac-2",
            commit_sha="deadbeef", human_pass=False, verdict="disagree", reviewer="Auto",
        )
        review_mod.record_review(
            ws_a, scope="audit", scope_id="audit-a1", acceptance_criterion_id="ac-3",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="hendra",
        )
        # Decoy: scope="run" in project A, must not count anywhere.
        review_mod.record_review(
            ws_a, scope="run", scope_id="run-1", acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="auto",
        )

        # Project B: 1 auto (agree), 2 human (1 agree, 1 disagree).
        review_mod.record_review(
            ws_b, scope="audit", scope_id="audit-b1", acceptance_criterion_id="ac-1",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="auto",
        )
        review_mod.record_review(
            ws_b, scope="audit", scope_id="audit-b1", acceptance_criterion_id="ac-2",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="reviewer-2",
        )
        review_mod.record_review(
            ws_b, scope="audit", scope_id="audit-b1", acceptance_criterion_id="ac-3",
            commit_sha="deadbeef", human_pass=False, verdict="disagree", reviewer="",
        )

        score = status_mod.get_operator_score(base_dir)

        a_audit_reviews = [r for r in review_mod.list_reviews(ws_a) if r["scope"] == "audit"]
        b_audit_reviews = [r for r in review_mod.list_reviews(ws_b) if r["scope"] == "audit"]
        expected_combined = calibration_mod.split_reviews_by_reviewer_kind(a_audit_reviews + b_audit_reviews)
        expected_a = calibration_mod.split_reviews_by_reviewer_kind(a_audit_reviews)
        expected_b = calibration_mod.split_reviews_by_reviewer_kind(b_audit_reviews)

        def _buckets_match(actual: dict, expected: dict, label: str) -> bool:
            for bucket in ("overall", "auto", "human"):
                a, e = actual[bucket], expected[bucket]
                if a["count"] != e["count"]:
                    print(f"    FAIL: {label}.{bucket}.count: expected {e['count']}, got {a['count']}")
                    return False
                for key in ("agreement_score", "kappa"):
                    av, ev = a[key], e[key]
                    ok = (av is None and ev is None) or (av is not None and ev is not None and abs(av - ev) < 1e-9)
                    if not ok:
                        print(f"    FAIL: {label}.{bucket}.{key}: expected {ev}, got {av}")
                        return False
            return True

        if not _buckets_match(score, expected_combined, "combined"):
            return 1
        if score["overall"]["count"] != 6:
            print(f"    FAIL: expected 6 combined scope='audit' reviews (3+3, run-scoped decoy excluded), got {score['overall']['count']}")
            return 1
        print("    ok: combined overall/auto/human split matches a hand-built tally across both projects, run-scoped decoy excluded")

        by_project = {p["project_id"]: p for p in score["projects"]}
        if not _buckets_match(by_project[proj_a], expected_a, f"projects[{proj_a}]"):
            return 1
        if not _buckets_match(by_project[proj_b], expected_b, f"projects[{proj_b}]"):
            return 1
        if by_project[proj_a]["overall"]["count"] != 3 or by_project[proj_b]["overall"]["count"] != 3:
            print(f"    FAIL: expected each project's own count to stay at 3 (not fused with the other), got "
                  f"{by_project[proj_a]['overall']['count']} / {by_project[proj_b]['overall']['count']}")
            return 1
        print("    ok: each project's own entry matches its own reviews alone, not averaged with the other project's")

        print("[3] a project that exists but has recorded no audit reviews still appears, count=0 everywhere ...")
        if proj_c not in by_project:
            print(f"    FAIL: expected {proj_c!r} to appear in projects even with zero reviews")
            return 1
        for bucket in ("overall", "auto", "human"):
            if by_project[proj_c][bucket] != EMPTY_BUCKET:
                print(f"    FAIL: expected a clean zero bucket for {proj_c!r}.{bucket}, got {by_project[proj_c][bucket]}")
                return 1
        print(f"    ok: {proj_c!r} present with count=0/None/None in every bucket, not omitted")

        print("[5] live rollup, not a cache: one more review changes the very next call, no persisted record written for it ...")
        review_mod.record_review(
            ws_a, scope="audit", scope_id="audit-a1", acceptance_criterion_id="ac-4",
            commit_sha="deadbeef", human_pass=True, verdict="agree", reviewer="auto",
        )
        score_after = status_mod.get_operator_score(base_dir)
        if score_after["overall"]["count"] != 7:
            print(f"    FAIL: expected combined count to grow to 7 after one more review, got {score_after['overall']['count']}")
            return 1
        if calibration_mod.list_review_calibrations(base_dir, proj_a) != []:
            print("    FAIL: get_operator_score must never write a review_calibration/*.json record as a side effect")
            return 1
        print("    ok: the extra review is reflected immediately, and no calibration record was persisted for it")

        describe_output = status_mod.describe_operator_score(score_after)
        if proj_a not in describe_output or proj_b not in describe_output or proj_c not in describe_output:
            print("    FAIL: describe_operator_score() should mention every project by id")
            return 1

        print("PASS: status.get_operator_score()")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
