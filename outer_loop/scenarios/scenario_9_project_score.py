"""
Scenario 9: status.get_project_score()/describe_project_score() -- the
two independent trust signals the control-plane UI now surfaces per
project, built against real committed audit findings and a real
calibration cycle, no mocked graph.get_state or fabricated return values.

Covers, for real:

  [1] audit_score picks the *latest* finished audit by commit time (file
      mtime), not by audit_id string -- audit_id is
      `audit-{uuid4().hex[:8]}`, random, so a naive reverse-alphabetical
      sort (which is exactly what the control-plane's own
      discover_audit_ids does, for a different purpose: enumeration, not
      "which one is newest") would silently pick the wrong one here. This
      scenario deliberately names the *older* audit so it sorts later
      alphabetically, and asserts get_project_score still picks the
      *newer* one.
  [2] audit_score's passed/total/score numbers are computed correctly
      from a real findings.json on disk.
  [3] calibration_cycles surfaces a real calibration.run_cycle_for_run()
      record (the same insufficient_data path scenario 7 exercises for
      real -- no LLM call needed), not a stub.
  [4] describe_project_score()'s rendered text mentions both the audit_id
      and the run_id/persona_id, not just a bare header.
  [5] A project with neither an audit nor a calibration cycle on file
      returns audit_score=None and calibration_cycles=[] -- not an
      error, not a fabricated zero.

Run:  python -m outer_loop.scenarios.scenario_9_project_score
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from .. import backlog_graph as backlog_graph_mod
from .. import calibration as calibration_mod
from .. import git_ops
from .. import status as status_mod


def main() -> int:
    print(f"\n{'=' * 72}\nstatus.get_project_score()\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario9-"))
    try:
        base_dir = tmp / "home"
        project_id = "scenario9-proj"
        workspace_path = git_ops.init_project(base_dir, project_id)

        print("[1]+[2] two finished audits, committed out of alphabetical order ...")
        # Named so alphabetical (reverse) sort would pick this one --
        # audit-zzzzzzzz sorts after audit-000000aa -- but it's committed
        # *first*, so it's actually the older one by real commit time.
        older_audit_id = "audit-zzzzzzzz"
        older_findings = [
            {"acceptance_criterion_id": "ac-1", "pass": True},
            {"acceptance_criterion_id": "ac-2", "pass": True},
        ]
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{older_audit_id}/findings.json": git_ops.dump_json(older_findings)},
            message=f"outer-loop: north-star audit {older_audit_id} -- record findings",
        )
        time.sleep(1.1)  # coarse mtime resolution on some filesystems -- be generous
        newer_audit_id = "audit-000000aa"
        newer_findings = [
            {"acceptance_criterion_id": "ac-1", "pass": True},
            {"acceptance_criterion_id": "ac-2", "pass": False},
            {"acceptance_criterion_id": "ac-3", "pass": True},
        ]
        git_ops.write_and_commit_outer_loop_files(
            workspace_path,
            {f"audits/{newer_audit_id}/findings.json": git_ops.dump_json(newer_findings)},
            message=f"outer-loop: north-star audit {newer_audit_id} -- record findings",
        )

        score_before_calibration = status_mod.get_project_score(base_dir, project_id)
        a = score_before_calibration["audit_score"]
        if a is None or a["audit_id"] != newer_audit_id:
            print(f"    FAIL: expected the newer audit ({newer_audit_id}) by commit time, got {a}")
            return 1
        if a["passed"] != 2 or a["total"] != 3 or abs(a["score"] - (2 / 3)) > 1e-9:
            print(f"    FAIL: expected 2/3 passed (0.667), got passed={a['passed']} total={a['total']} score={a['score']}")
            return 1
        if score_before_calibration["calibration_cycles"] != []:
            print(f"    FAIL: expected no calibration cycles yet, got {score_before_calibration['calibration_cycles']}")
            return 1
        print(f"    ok: picked {newer_audit_id} (newer by mtime, not {older_audit_id} which sorts first alphabetically), 2/3 passed")

        print("[3] a real calibration cycle, same insufficient_data path scenario 7 exercises ...")
        persona = {"id": "persona-1", "name": "Casual User", "role": "end user", "disposition": "impatient"}
        git_ops.write_and_commit_outer_loop_files(
            workspace_path, {"personas.json": git_ops.dump_json([persona])}, message="seed persona"
        )
        run_worktree = base_dir / "worktrees" / project_id / "run-1"
        (run_worktree / git_ops.OUTER_LOOP_DIR).mkdir(parents=True)
        run_findings = [
            {"acceptance_criterion_id": "ac-1", "persona_id": "persona-1", "grading_provider": "fake", "pass": True, "reason": "looks fine"},
        ]
        (run_worktree / git_ops.OUTER_LOOP_DIR / "evaluation_findings.json").write_text(json.dumps(run_findings))
        backlog_graph_mod.log_observation(
            base_dir, project_id, summary="one user said it worked great",
            run_id=f"{project_id}/run-1", evidence={"acceptance_criterion_id": "ac-1", "criterion_verdict": True},
        )
        record = calibration_mod.run_cycle_for_run(base_dir, project_id, 1, persona_id="persona-1", min_batch_size=8)
        if record["status"] != "insufficient_data":
            print(f"    FAIL: expected insufficient_data, got {record['status']}")
            return 1
        print("    ok: cycle recorded")

        print("[3b] get_project_score() now surfaces that cycle alongside the unchanged audit score ...")
        score = status_mod.get_project_score(base_dir, project_id)
        if score["audit_score"]["audit_id"] != newer_audit_id:
            print(f"    FAIL: audit_score changed unexpectedly after a calibration cycle: {score['audit_score']}")
            return 1
        cycles = score["calibration_cycles"]
        if len(cycles) != 1 or cycles[0]["cycle_id"] != record["cycle_id"] or cycles[0]["run_id"] != f"{project_id}/run-1":
            print(f"    FAIL: expected exactly the one real cycle, got {cycles}")
            return 1
        print("    ok: calibration_cycles carries the real record, audit_score untouched")

        print("[4] describe_project_score() mentions both signals by name ...")
        text = status_mod.describe_project_score(score)
        for needle in (newer_audit_id, f"{project_id}/run-1", "persona-1", "insufficient_data"):
            if needle not in text:
                print(f"    FAIL: {needle!r} missing from rendered text:\n{text}")
                return 1
        print("    ok: rendered text names the audit, the run, the persona, and the cycle's status")

        print("[5] a project with nothing on file returns None/[], not an error ...")
        empty_project_id = "scenario9-empty-proj"
        git_ops.init_project(base_dir, empty_project_id)
        empty_score = status_mod.get_project_score(base_dir, empty_project_id)
        if empty_score["audit_score"] is not None or empty_score["calibration_cycles"] != []:
            print(f"    FAIL: expected a clean None/[] for an untouched project, got {empty_score}")
            return 1
        status_mod.describe_project_score(empty_score)  # must not raise
        print("    ok: untouched project scores cleanly as None/[]")

        print("PASS: status.get_project_score()")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
