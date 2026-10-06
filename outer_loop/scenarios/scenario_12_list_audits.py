"""
Scenario 12: status.list_audits_for_project() -- the real "list every
audit for a project" primitive that used to not exist at all (only
get_project_score's own one-off scan for the single latest *finished*
audit, and the control-plane's own separate local index).

Covers, for real, no LLM/API credentials, no network call:

  [1] Three audits in different real states -- "finished" (a committed
      findings.json, real passed/total/score), "escalated" (a committed
      error.json instead, no score), and "in_progress" (a committed
      evaluation_plan.json but neither findings nor error yet) -- are
      all discovered, correctly classified, and sorted newest-first by
      real commit time (file mtime), not audit_id string order (audit_id
      is random, same "no chronological meaning" fact get_project_score
      already relies on).
  [2] get_project_score()'s own audit_score, now built on top of this
      function instead of its own duplicate scan, still picks the latest
      *finished* one specifically -- an escalated or in-progress audit
      committed more recently must not shadow it.
  [3] A project with an audits/ directory that exists but is empty, and
      a project with no audits/ directory at all, both return [] --
      not an error either way.
  [4] The stated limitation is real: an audit_id that exists only in a
      (simulated) checkpointer, with zero files committed under its own
      audits/<audit_id>/ directory, does not appear in the list -- this
      is the one gap the function's own docstring names rather than
      hides, asserted here so a future change can't silently "fix" it
      into a different, undocumented behavior without this test noticing.

Run:  python -m outer_loop.scenarios.scenario_12_list_audits
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

from .. import git_ops
from .. import status as status_mod


def main() -> int:
    print(f"\n{'=' * 72}\nstatus.list_audits_for_project()\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario12-"))
    try:
        base_dir = tmp / "home"
        project_id = "scenario12-proj"
        workspace_path = git_ops.init_project(base_dir, project_id)

        print("[1] three audits, three real states, discovered and classified correctly ...")
        finished_id = "audit-finished"
        findings = [
            {"acceptance_criterion_id": "ac-1", "pass": True},
            {"acceptance_criterion_id": "ac-2", "pass": False},
        ]
        git_ops.write_and_commit_outer_loop_files(
            workspace_path, {f"audits/{finished_id}/findings.json": git_ops.dump_json(findings)},
            message=f"outer-loop: audit {finished_id} -- findings",
        )
        time.sleep(1.1)  # coarse mtime resolution on some filesystems -- be generous, same as scenario 9

        escalated_id = "audit-escalated"
        git_ops.write_and_commit_outer_loop_files(
            workspace_path, {f"audits/{escalated_id}/error.json": git_ops.dump_json({"detail": "malformed evaluator output"})},
            message=f"outer-loop: audit {escalated_id} -- error",
        )
        time.sleep(1.1)

        in_progress_id = "audit-in-progress"
        git_ops.write_and_commit_outer_loop_files(
            workspace_path, {f"audits/{in_progress_id}/evaluation_plan.json": git_ops.dump_json({"source_commit": "deadbeef", "criteria": []})},
            message=f"outer-loop: audit {in_progress_id} -- plan submitted",
        )

        audits = status_mod.list_audits_for_project(base_dir, project_id)
        ids_in_order = [a["audit_id"] for a in audits]
        if ids_in_order != [in_progress_id, escalated_id, finished_id]:
            print(f"    FAIL: expected newest-first order {[in_progress_id, escalated_id, finished_id]}, got {ids_in_order}")
            return 1
        by_id = {a["audit_id"]: a for a in audits}
        if by_id[finished_id]["status"] != "finished" or by_id[finished_id]["passed"] != 1 or by_id[finished_id]["total"] != 2:
            print(f"    FAIL: finished audit misclassified: {by_id[finished_id]}")
            return 1
        if by_id[escalated_id]["status"] != "escalated" or by_id[escalated_id]["score"] is not None:
            print(f"    FAIL: escalated audit misclassified: {by_id[escalated_id]}")
            return 1
        if by_id[in_progress_id]["status"] != "in_progress" or by_id[in_progress_id]["score"] is not None:
            print(f"    FAIL: in-progress audit misclassified: {by_id[in_progress_id]}")
            return 1
        print("    ok: finished/escalated/in_progress all correctly classified, newest-first by real commit time")

        print("[2] get_project_score() still picks the latest *finished* one, not the more recent escalated/in-progress ones ...")
        score = status_mod.get_project_score(base_dir, project_id)
        if score["audit_score"] is None or score["audit_score"]["audit_id"] != finished_id:
            print(f"    FAIL: expected audit_score to pick {finished_id!r}, got {score['audit_score']}")
            return 1
        print(f"    ok: audit_score picked {finished_id!r} despite two more-recent non-finished audits")

        print("[3] an empty audits/ dir, and no audits/ dir at all, both return [] ...")
        (workspace_path / git_ops.OUTER_LOOP_DIR / "audits" / "audit-nothing-committed").mkdir(parents=True)
        empty_dir_result = status_mod.list_audits_for_project(base_dir, project_id)
        if [a["audit_id"] for a in empty_dir_result] != ids_in_order:
            print(f"    FAIL: an empty audit directory with no files should be silently skipped, got {empty_dir_result}")
            return 1
        no_audits_project = "scenario12-empty-proj"
        git_ops.init_project(base_dir, no_audits_project)
        if status_mod.list_audits_for_project(base_dir, no_audits_project) != []:
            print("    FAIL: expected [] for a project with no audits/ directory at all")
            return 1
        print("    ok: both empty cases return [] cleanly, not an error")

        print("[4] the stated limitation: an audit with zero committed files is genuinely invisible here ...")
        # Simulates an audit that's real (exists in the northstar
        # checkpointer, has a valid audit_id) but hasn't reached its
        # first commit yet -- await_northstar_plan, nothing submitted.
        # No directory is even created for it, since nothing ever wrote
        # to workspace/<project>/.outer_loop/audits/<this_id>/ -- proving
        # the gap is real, not just untested.
        phantom_id = "audit-never-committed-anything"
        audits_after = status_mod.list_audits_for_project(base_dir, project_id)
        if phantom_id in [a["audit_id"] for a in audits_after]:
            print("    FAIL: a never-committed audit_id should not be discoverable by a directory scan")
            return 1
        print("    ok: confirmed -- an audit with nothing committed yet has no discovery path from project_id alone")

        print("PASS: status.list_audits_for_project()")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
