"""
Scenario 7: calibration.py's real plumbing (persona lookup, observation
filtering, evaluation_findings loading, the git-backed calibration/
record, and personas.json's append-only convention), plus kappa.py's
pairing/statistic. Same "test our own new code for real, stand in only
for the part that needs external credentials" split scenario 5 uses for
opencode: calibration_graph.run_calibration_cycle's own insufficient_data
path returns before ever calling an LLM (see its own source), so that
half is exercised for real; the "completed" path (which does call an
LLM -- see llm.get_llm) is instead exercised via a monkeypatched
run_calibration_cycle, since re-proving that a real LLM call works is
calibration_graph.py's own concern (same pattern every other agentic
node in this codebase already relies on), not this scenario's.

Covers, for real:

  [1] kappa.cohens_kappa()'s own edge cases: too few pairs, a single
      unanimous label, real disagreement, and perfect chance-corrected
      agreement -- see kappa.py's own docstring for why each returns
      what it does.
  [2] calibration_graph._paired_kappa_labels()'s fail-closed pairing
      convention: an observation only contributes a pair when its
      evidence dict carries both acceptance_criterion_id (str) and
      criterion_verdict (bool) -- prose-only evidence (the common case)
      contributes nothing, not a guess.
  [3] calibration.run_cycle_for_run()'s insufficient_data path, real end
      to end against a real project/run/persona/observations on disk: no
      LLM call happens (batch too small), but kappa is still computed
      from the batch's one structured observation, and the calibration/
      record is still written and git-committed.
  [4] The same call's "completed, with a proposed persona revision" path,
      with calibration_graph.run_calibration_cycle monkeypatched to avoid
      a real LLM call: confirms the new persona is *appended* to
      personas.json (existing entries untouched), and that
      calibration.list_cycles() surfaces both cycles, newest first.
  [5] Error paths: an unknown persona_id raises ValueError; a run with no
      evaluation_findings.json raises FileNotFoundError.

Run:  python -m outer_loop.scenarios.scenario_7_calibration
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from .. import calibration as calibration_mod
from .. import calibration_graph as calibration_graph_mod
from .. import git_ops
from ..kappa import cohens_kappa


def main() -> int:
    print(f"\n{'=' * 72}\ncalibration.py + kappa.py\n{'=' * 72}")

    print("[1] cohens_kappa()'s own edge cases ...")
    checks = [
        ([], None, "empty"),
        ([(True, True)], None, "single pair"),
        ([(True, True), (True, True), (True, True)], None, "unanimous single label"),
        ([(True, False), (False, True)], -1.0, "perfect chance-level disagreement, balanced 2x2"),
        ([(True, True), (False, False), (True, True), (False, False)], 1.0, "perfect agreement, balanced 2x2"),
    ]
    for pairs, expected, label in checks:
        got = cohens_kappa(pairs)
        ok = (got is None and expected is None) or (got is not None and expected is not None and abs(got - expected) < 1e-9)
        if not ok:
            print(f"    FAIL: {label}: expected {expected!r}, got {got!r}")
            return 1
    print("    ok: all 5 edge cases match")

    print("[2] _paired_kappa_labels()'s fail-closed evidence convention ...")
    findings = [
        {"acceptance_criterion_id": "ac-1", "pass": True},
        {"acceptance_criterion_id": "ac-2", "pass": False},
    ]
    observations = [
        {"evidence": {"acceptance_criterion_id": "ac-1", "criterion_verdict": True}},  # pairs: (True, True)
        {"evidence": {"acceptance_criterion_id": "ac-2", "criterion_verdict": True}},  # pairs: (True, False)
        {"evidence": {"summary_only": "prose, no structured verdict"}},  # skipped
        {"evidence": {"acceptance_criterion_id": "ac-1", "criterion_verdict": "yes"}},  # skipped -- not a bool
        {"evidence": {"acceptance_criterion_id": "ac-99", "criterion_verdict": True}},  # skipped -- no matching finding
    ]
    pairs = calibration_graph_mod._paired_kappa_labels(observations, findings)
    if sorted(pairs) != sorted([(True, True), (True, False)]):
        print(f"    FAIL: expected exactly the two well-formed pairs, got {pairs}")
        return 1
    print("    ok: 3 of 5 observations correctly excluded, 2 correctly paired")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario7-"))
    try:
        base_dir = tmp / "home"
        project_id = "scenario7-proj"
        workspace_path = git_ops.init_project(base_dir, project_id)

        persona = {"id": "persona-1", "name": "Casual User", "role": "end user", "disposition": "impatient"}
        git_ops.write_and_commit_outer_loop_files(
            workspace_path, {"personas.json": git_ops.dump_json([persona])}, message="seed persona"
        )

        run_worktree = base_dir / "worktrees" / project_id / "run-1"
        (run_worktree / git_ops.OUTER_LOOP_DIR).mkdir(parents=True)
        run_findings = [
            {"acceptance_criterion_id": "ac-1", "persona_id": "persona-1", "grading_provider": "fake",
             "pass": True, "reason": "looks fine"},
        ]
        (run_worktree / git_ops.OUTER_LOOP_DIR / "evaluation_findings.json").write_text(json.dumps(run_findings))

        print("[3] run_cycle_for_run(): insufficient_data path, real end to end ...")
        from .. import backlog_graph as backlog_graph_mod
        backlog_graph_mod.log_observation(
            base_dir, project_id, summary="one user said it worked great",
            run_id=f"{project_id}/run-1", evidence={"acceptance_criterion_id": "ac-1", "criterion_verdict": True},
        )
        record1 = calibration_mod.run_cycle_for_run(base_dir, project_id, 1, persona_id="persona-1", min_batch_size=8)
        if record1["status"] != "insufficient_data":
            print(f"    FAIL: expected insufficient_data with 1 observation < min_batch_size=8, got {record1['status']}")
            return 1
        if record1.get("agreement_score") is not None:
            print(f"    FAIL: expected agreement_score None on the insufficient_data path, got {record1['agreement_score']}")
            return 1
        if record1.get("kappa") is not None:
            # cohens_kappa itself requires >= 2 pairs to mean anything (see
            # kappa.py's own docstring) -- one structured observation is
            # exactly the case that returns None, not a real value; this
            # is kappa.py's own honesty check, exercised here for real.
            print(f"    FAIL: expected kappa=None with only 1 structured pair (< kappa's own 2-pair floor), got {record1.get('kappa')}")
            return 1
        cal_path = workspace_path / git_ops.OUTER_LOOP_DIR / calibration_mod.CALIBRATION_SUBDIR / f"{record1['cycle_id']}.json"
        if not cal_path.exists():
            print(f"    FAIL: expected a committed record at {cal_path}")
            return 1
        print("    ok: insufficient_data status, no LLM call needed, kappa correctly None (only 1 pair), record committed")

        # Add a second structured observation so [4]'s own kappa story
        # (still None there, deliberately -- see [4] below) has more than
        # one real pair to have been thin on, not zero.
        backlog_graph_mod.log_observation(
            base_dir, project_id, summary="a second user also had a fine experience",
            run_id=f"{project_id}/run-1", evidence={"acceptance_criterion_id": "ac-1", "criterion_verdict": True},
        )

        print("[4] run_cycle_for_run(): 'completed' path with a proposed persona, LLM call monkeypatched ...")
        real_run_calibration_cycle = calibration_mod.run_calibration_cycle
        new_persona_stub = {**persona, "id": "persona-1-v2", "version_number": 2, "disposition": "very impatient", "superseded_from": "persona-1"}

        def _fake_run_calibration_cycle(**kwargs):
            return {
                "status": "completed", "agreement_score": 0.5, "kappa": None,
                "findings": "fake: disagreement clustered on tone", "triggers_new_run": False,
                "new_persona": new_persona_stub,
            }

        calibration_mod.run_calibration_cycle = _fake_run_calibration_cycle
        try:
            record2 = calibration_mod.run_cycle_for_run(base_dir, project_id, 1, persona_id="persona-1", min_batch_size=1)
        finally:
            calibration_mod.run_calibration_cycle = real_run_calibration_cycle

        if record2["status"] != "completed" or record2["new_persona"]["id"] != "persona-1-v2":
            print(f"    FAIL: unexpected record2: {record2}")
            return 1
        personas_raw = git_ops.read_worktree_file(workspace_path, f"{git_ops.OUTER_LOOP_DIR}/personas.json")
        pool = json.loads(personas_raw)
        if len(pool) != 2 or pool[0]["id"] != "persona-1" or pool[1]["id"] != "persona-1-v2":
            print(f"    FAIL: expected personas.json to have both the original (untouched) and the new version appended, got {pool}")
            return 1
        print("    ok: new persona version appended, original left untouched")

        cycles = calibration_mod.list_cycles(base_dir, project_id)
        if len(cycles) != 2 or cycles[0]["cycle_id"] != record2["cycle_id"]:
            print(f"    FAIL: expected list_cycles to return both cycles, newest first; got {[c['cycle_id'] for c in cycles]}")
            return 1
        print("    ok: list_cycles() surfaces both cycles, newest first")

        print("[5] error paths: unknown persona_id, missing evaluation_findings.json ...")
        try:
            calibration_mod.run_cycle_for_run(base_dir, project_id, 1, persona_id="no-such-persona")
            print("    FAIL: expected ValueError for an unknown persona_id")
            return 1
        except ValueError:
            pass
        try:
            calibration_mod.run_cycle_for_run(base_dir, project_id, 2, persona_id="persona-1")
            print("    FAIL: expected FileNotFoundError for a run with no evaluation_findings.json")
            return 1
        except FileNotFoundError:
            pass
        print("    ok: both error paths raise the right exception")

        print("PASS: calibration.py + kappa.py")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
