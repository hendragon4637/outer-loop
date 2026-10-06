"""
Scenario 14: harness_supervisor.run_elicitation_auto() and
run_bootstrap_cycle() -- the "gather experience data" bootstrap flow's
mechanical half (see harness_supervisor's own docstrings, and the task
tracker item "Gather-experience-data bootstrap flow"). Exercised against
the same fake `opencode`/`promptfoo` stand-in scripts scenario 5 already
uses (a real worktree, a real git history, a real LangGraph interrupt/
resume cycle -- three times over, once per graph -- and real merges/
worktrees, all fake only at the two edges: the opencode subprocess and
the promptfoo subprocess).

Covers, for real (no LLM/API credentials, no real opencode/promptfoo, no
real systemd -- see sandbox.py's own fallback for why that's fine here):

  [1] run_elicitation_auto() end to end, called directly: a fresh draft
      session paused at await_elicitation, a fake `opencode --agent
      elicitation-auto` that reads .outer_loop/north_star.json out of the
      disposable worktree it's pointed at (proving it's a real checkout
      of master, not a stub path) and returns a persona + task-spec
      draft, and the real supply_elicitation call that follows,
      committing a real backlog entry.
  [2] run_bootstrap_cycle() on a brand-new project: init_project +
      update_north_star + elicitation + a full inner-loop-to-promotion
      pass (real Makefile/AGENTS.md committed by the fake inner-loop-auto,
      a real `make install`, a real merge to master) + a north-star audit
      that reaches real findings via the same fake promptfoo scenario 5
      already proves out for a run's own evaluate() -- status "audited",
      with a real passed/total/score on disk (status.list_audits_for_
      project's own shape). Every run this scenario drives goes through
      BOTH await_inner_loop and await_evaluation_plan -- the plan stage
      is ON by default as of v3 (harness_supervisor.run_bootstrap_cycle's
      own `enable_evaluation_plan` defaults True, same as graph.start_run
      itself) -- exercised here via the same "eval-plan-auto-run /
      eval-plan-auto-northstar" catch-all branch scenario_10 already
      proves an empty compiled plan (source_commit + criteria: []) is a
      valid degenerate case ("run a full agentic pass on everything").
  [3] The recurring-project path: calling run_bootstrap_cycle() again for
      the SAME project_id, this time with a (different) north_star
      supplied -- confirms it's ignored, not overwritten (the original
      purpose is still on disk, and the cycle's own returned dict says so
      in "note"), and confirms a second, independent backlog entry + run
      + audit are produced (run_number=2, a different audit_id).
  [4] The run_not_promoted path: a fake inner-loop-auto that reports
      "blocked" makes drive_run_to_outcome give up -- run_bootstrap_cycle
      returns status "run_not_promoted" and never attempts a north-star
      audit at all (no new audit_id appears in status.
      list_audits_for_project after this call).
  [5] The precondition guard: calling run_elicitation_auto against a
      draft session that isn't paused at await_elicitation (one that's
      already finished) raises SupervisorError rather than doing
      anything -- checked directly against [1]'s own already-finished
      session, so this needs no separate fixture.
  [6] The optional/probabilistic audit leg: `run_audit=False` forced on a
      promoted run makes run_bootstrap_cycle stop at "run_promoted_no_
      audit" with "audit_decided": False and no audit_id/audit keys at
      all -- no north-star audit is triggered, confirmed against status.
      list_audits_for_project staying unchanged. (`run_audit=True`,
      exercised implicitly by [1]/[2]/[3] passing it explicitly to stay
      deterministic, is the complementary forced-on case.)
  [7] run_audit_only() called directly, independent of any elicit-run
      cycle -- the "audit-first cycle" entry point: triggers a third,
      independent audit for [1]'s own already-existing project and drives
      it to real findings, same "audited"/audit_id/audit shape run_
      bootstrap_cycle's own audit leg produces, proving the extraction
      didn't change behavior.
  [8] run_from_backlog_entry() called directly against a backlog entry
      drafted with NO opencode involved at all -- a real start_backlog_
      draft + supply_elicitation pair, called directly the same way a
      live draft_start/draft_elicit-driven session (human or Claude
      itself) would produce one -- proving elicitation is genuinely
      swappable now, not just that run_bootstrap_cycle still works via
      its own internal delegation to this same function. Asserts the
      fake opencode's elicitation-auto branch is never hit for this run
      (only inner-loop-auto/eval-plan calls happen).

Run:  python -m outer_loop.scenarios.scenario_14_bootstrap_cycle
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import textwrap
from pathlib import Path

from .. import backlog_graph as backlog_graph_mod
from .. import git_ops
from .. import harness_supervisor
from .. import status as status_mod

_NORTH_STAR_A = {
    "purpose": "Help a user track something reliably.",
    "stakeholders": [],
    "capabilities": [{"id": "C-1", "statement": "The system can record and retrieve an item."}],
    "invariants": [],
    "qualities": [],
    "boundaries": [],
    "delivery": [],
    "acceptance_criteria": [
        {"id": "nsac-1", "persona_id": "persona-1", "statement": "The system can record and retrieve an item (supports C-1).",
         "classification": "structural", "target_id": "C-1"}
    ],
}
_NORTH_STAR_B = {**_NORTH_STAR_A, "purpose": "A different invented purpose that should never make it to disk."}

_FAKE_PROMPTFOO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    # Same stand-in scenario_5_harness_supervisor.py uses -- a real
    # `promptfoo` binary on PATH, intercepting evaluation_runner.
    # run_promptfoo_eval regardless of which graph (run or north-star
    # audit) called it.
    import json, sys

    def _arg(name):
        i = sys.argv.index(name)
        return sys.argv[i + 1]

    out_path = _arg("-o")
    result = {"results": {"results": [
        {"vars": {"persona_id": "persona-1", "criterion_id": "ac-1"},
         "provider": {"id": "fake"},
         "gradingResult": {"pass": True, "score": 1, "reason": "fake promptfoo: looks fine"}}
    ]}}
    with open(out_path, "w") as f:
        json.dump(result, f)
    """
)

_FAKE_OPENCODE = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys, subprocess

    def _arg(name):
        i = sys.argv.index(name)
        return sys.argv[i + 1]

    agent = _arg("--agent")
    worktree = _arg("--dir")

    call_log = os.environ.get("SCENARIO14_CALL_LOG")
    if call_log:
        with open(call_log, "a") as f:
            f.write(agent + "\\n")

    def emit(report):
        print("some narrative opencode-ish output first")
        print(json.dumps({"type": "message", "text": "```json\\n" + json.dumps(report) + "\\n```"}))

    if agent == "elicitation-auto":
        # Prove this is a real checkout of master, not a stub path: read
        # the actual north_star.json this project was given.
        with open(f"{worktree}/.outer_loop/north_star.json") as f:
            on_disk = json.load(f)["north_star"]
        assert on_disk["purpose"] == os.environ["SCENARIO14_EXPECTED_PURPOSE"], (
            f"elicitation-auto saw the wrong north star: {on_disk['purpose']!r}"
        )
        report = {
            "status": "done",
            "new_personas": [{"id": "persona-1", "name": "Test User", "role": "primary user",
                               "disposition": "wants it to just work"}],
            "task_spec_draft": {
                "objective_summary": "Scenario 14 fixture task.",
                "acceptance_criteria": [
                    {"id": "ac-1", "persona_id": "persona-1", "statement": "does the thing", "classification": "structural"}
                ],
                "confidence": "high",
            },
            "notes": "fake elicitation-auto, scenario 14",
        }
        emit(report)
    elif agent == "inner-loop-auto" and os.environ.get("SCENARIO14_BLOCKED") == "1":
        report = {"status": "blocked", "inner_loop_gate_status": "failed",
                   "commit_sha": None, "summary": "fake: genuinely ambiguous criterion", "test_passed": None}
        emit(report)
    elif agent == "inner-loop-auto":
        # Content must differ on every call -- a recurring project's
        # run-2+ worktree is cut from a master that already has run-1's
        # Makefile/AGENTS.md merged in, so a byte-identical rewrite would
        # be a genuine no-op commit (git would rightly refuse it). The
        # worktree's own directory name (run-1, run-2, ...) is unique per
        # call, so embedding it is enough to guarantee a real diff.
        marker = os.path.basename(worktree)
        with open(f"{worktree}/Makefile", "w") as f:
            f.write("install:\\n\\t@true\\nrun:\\n\\t@true\\ntest:\\n\\t@true\\nready:\\n\\t@true\\nstop:\\n\\t@true\\n"
                     f"# {marker}\\n")
        with open(f"{worktree}/AGENTS.md", "w") as f:
            f.write(f"# fake project\\nBuilt by scenario_14's fake opencode stand-in, for {marker}.\\n")
        subprocess.run(["git", "add", "Makefile", "AGENTS.md"], cwd=worktree, check=True)
        subprocess.run(["git", "-c", "user.email=x@x", "-c", "user.name=x",
                         "commit", "-m", "fake inner-loop-auto work"], cwd=worktree, check=True)
        report = {"status": "done", "inner_loop_gate_status": "passed",
                  "commit_sha": "ignored-by-supervisor", "summary": "did the fake thing", "test_passed": True}
        emit(report)
    else:  # eval-plan-auto-run / eval-plan-auto-northstar
        report = {"source_commit": "deadbeef", "criteria": [], "unresolved": []}
        emit(report)
    """
)


def main() -> int:
    print(f"\n{'=' * 72}\nharness_supervisor.run_elicitation_auto() / run_bootstrap_cycle()\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario14-"))
    fake_bin = tmp / "fakebin"
    fake_bin.mkdir()
    opencode_path = fake_bin / "opencode"
    opencode_path.write_text(_FAKE_OPENCODE)
    opencode_path.chmod(opencode_path.stat().st_mode | stat.S_IEXEC)
    promptfoo_path = fake_bin / "promptfoo"
    promptfoo_path.write_text(_FAKE_PROMPTFOO)
    promptfoo_path.chmod(promptfoo_path.stat().st_mode | stat.S_IEXEC)
    os.environ["PATH"] = f"{fake_bin}:{os.environ['PATH']}"
    os.environ["OUTER_LOOP_SANDBOX_DISABLED"] = "1"
    os.environ["SCENARIO14_EXPECTED_PURPOSE"] = _NORTH_STAR_A["purpose"]
    call_log = tmp / "opencode_calls.log"
    os.environ["SCENARIO14_CALL_LOG"] = str(call_log)

    base_dir = tmp / "home"
    project_id = "scenario14-proj"
    try:
        print("[1]+[2] run_bootstrap_cycle() on a brand-new project, straight through to a real audit ...")
        cycle = harness_supervisor.run_bootstrap_cycle(base_dir, project_id, north_star=_NORTH_STAR_A, run_audit=True)
        if cycle.get("status") != "audited":
            print(f"    FAIL: expected status 'audited', got {cycle}")
            return 1
        if cycle.get("audit_decided") is not True:
            print(f"    FAIL: expected audit_decided True (forced), got {cycle.get('audit_decided')!r}")
            return 1
        if cycle["run_number"] != 1 or cycle["run_outcome"].get("outcome") != "promoted":
            print(f"    FAIL: expected run-1 promoted, got {cycle['run_outcome']}")
            return 1
        audit = cycle["audit"]
        if audit is None or audit["status"] != "finished" or audit["passed"] != 1 or audit["total"] != 1:
            print(f"    FAIL: expected one finished audit with 1/1, got {audit}")
            return 1
        ns_raw = git_ops.read_worktree_file(base_dir / "workspace" / project_id, f"{git_ops.OUTER_LOOP_DIR}/north_star.json")
        if json.loads(ns_raw)["north_star"]["purpose"] != _NORTH_STAR_A["purpose"]:
            print("    FAIL: the invented north star wasn't actually persisted")
            return 1
        print(f"    ok: backlog entry {cycle['backlog_entry']['task_spec_id']} drafted, run-1 promoted, "
              f"audit {cycle['audit_id']} finished 1/1")

        print("[5] run_elicitation_auto() against an already-finished draft session raises SupervisorError ...")
        bg = backlog_graph_mod.build_backlog_graph(
            backlog_graph_mod.build_backlog_checkpointer(str(base_dir / "backlog.db"))
        )
        result, config = backlog_graph_mod.start_backlog_draft(bg, project_id=project_id, base_dir=base_dir)
        draft_id = config["configurable"]["thread_id"]
        # Finish this session immediately via the real, direct call (not
        # the harness) -- standing in for "a session that already ran to
        # completion by some other means" so [5] has a mismatched-pause
        # fixture without spending a second fake-opencode round trip.
        backlog_graph_mod.supply_elicitation(
            bg, config,
            new_personas=[],
            task_spec_draft={
                "objective_summary": "already finished by hand",
                "acceptance_criteria": [{"id": "ac-x", "persona_id": "persona-1", "statement": "x", "classification": "structural"}],
                "confidence": "high",
            },
        )
        try:
            harness_supervisor.run_elicitation_auto(base_dir, draft_id, project_id=project_id)
            print("    FAIL: expected SupervisorError against an already-finished draft session")
            return 1
        except harness_supervisor.SupervisorError:
            print("    ok: precondition guard correctly refuses a session not paused at await_elicitation")

        print("[3] a second cycle on the SAME project: north_star ignored, a second real backlog entry + run + audit ...")
        os.environ["SCENARIO14_EXPECTED_PURPOSE"] = _NORTH_STAR_A["purpose"]  # still A -- B must never reach the fake agent's assertion
        cycle2 = harness_supervisor.run_bootstrap_cycle(base_dir, project_id, north_star=_NORTH_STAR_B, run_audit=True)
        if cycle2.get("status") != "audited":
            print(f"    FAIL: expected status 'audited' again, got {cycle2}")
            return 1
        if "note" not in cycle2 or "ignored" not in cycle2["note"]:
            print(f"    FAIL: expected a note about the ignored north_star, got {cycle2.get('note')!r}")
            return 1
        if cycle2["run_number"] != 2:
            print(f"    FAIL: expected run_number 2 on the recurring project, got {cycle2['run_number']}")
            return 1
        if cycle2["audit_id"] == cycle["audit_id"]:
            print("    FAIL: expected a distinct second audit_id")
            return 1
        ns_raw_after = git_ops.read_worktree_file(base_dir / "workspace" / project_id, f"{git_ops.OUTER_LOOP_DIR}/north_star.json")
        if json.loads(ns_raw_after)["north_star"]["purpose"] != _NORTH_STAR_A["purpose"]:
            print("    FAIL: the recurring project's original north star was overwritten")
            return 1
        all_audits = status_mod.list_audits_for_project(base_dir, project_id)
        if len(all_audits) != 2:
            print(f"    FAIL: expected 2 audits on file for this recurring project, got {len(all_audits)}")
            return 1
        print(f"    ok: run-2 promoted, audit {cycle2['audit_id']} finished, original north star untouched, "
              f"north_star B never reached the fake agent")

        print("[4] a run that never promotes -> status 'run_not_promoted', no audit attempted ...")
        os.environ["SCENARIO14_BLOCKED"] = "1"
        try:
            other_project = "scenario14-proj-blocked"
            os.environ["SCENARIO14_EXPECTED_PURPOSE"] = _NORTH_STAR_A["purpose"]
            cycle3 = harness_supervisor.run_bootstrap_cycle(
                base_dir, other_project, north_star=_NORTH_STAR_A, max_retries=1,
            )
        finally:
            os.environ.pop("SCENARIO14_BLOCKED", None)
        if cycle3.get("status") != "run_not_promoted":
            print(f"    FAIL: expected status 'run_not_promoted', got {cycle3}")
            return 1
        if "audit_id" in cycle3 or "audit" in cycle3:
            print(f"    FAIL: expected no audit attempted at all, got {cycle3}")
            return 1
        if status_mod.list_audits_for_project(base_dir, other_project) != []:
            print("    FAIL: expected zero audits for the project whose run never promoted")
            return 1
        print(f"    ok: run stopped ({cycle3['run_outcome']['reason']}), status 'run_not_promoted', no audit attempted")

        print("[6] run_audit=False forced on a promoted run -> 'run_promoted_no_audit', no audit triggered ...")
        noaudit_project = "scenario14-proj-noaudit"
        os.environ["SCENARIO14_EXPECTED_PURPOSE"] = _NORTH_STAR_A["purpose"]
        cycle4 = harness_supervisor.run_bootstrap_cycle(
            base_dir, noaudit_project, north_star=_NORTH_STAR_A, run_audit=False,
        )
        if cycle4.get("status") != "run_promoted_no_audit":
            print(f"    FAIL: expected status 'run_promoted_no_audit', got {cycle4}")
            return 1
        if cycle4.get("audit_decided") is not False:
            print(f"    FAIL: expected audit_decided False (forced), got {cycle4.get('audit_decided')!r}")
            return 1
        if "audit_id" in cycle4 or "audit" in cycle4:
            print(f"    FAIL: expected no audit_id/audit keys when the audit leg is skipped, got {cycle4}")
            return 1
        if status_mod.list_audits_for_project(base_dir, noaudit_project) != []:
            print("    FAIL: expected zero audits for the project whose audit leg was forced off")
            return 1
        print(f"    ok: run-1 promoted for {noaudit_project}, audit leg skipped, status 'run_promoted_no_audit'")

        print("[7] run_audit_only() called directly (the audit-first cycle entry point) ...")
        audit_only_result = harness_supervisor.run_audit_only(base_dir, project_id)
        if audit_only_result.get("status") != "audited":
            print(f"    FAIL: expected status 'audited', got {audit_only_result}")
            return 1
        if audit_only_result["audit_id"] in (cycle["audit_id"], cycle2["audit_id"]):
            print("    FAIL: expected a third, distinct audit_id")
            return 1
        audit_only_summary = audit_only_result["audit"]
        if audit_only_summary is None or audit_only_summary["status"] != "finished" or audit_only_summary["passed"] != 1:
            print(f"    FAIL: expected a finished 1/1 audit, got {audit_only_summary}")
            return 1
        if len(status_mod.list_audits_for_project(base_dir, project_id)) != 3:
            print("    FAIL: expected 3 audits on file for the recurring project after run_audit_only()")
            return 1
        print(f"    ok: standalone audit {audit_only_result['audit_id']} finished 1/1, independent of any elicit-run cycle")

        print("[8] run_from_backlog_entry() against a backlog entry drafted with NO opencode elicitation at all ...")
        calls_before = call_log.read_text().count("elicitation-auto") if call_log.exists() else 0
        bg8 = backlog_graph_mod.build_backlog_graph(
            backlog_graph_mod.build_backlog_checkpointer(str(base_dir / "backlog.db"))
        )
        result8, config8 = backlog_graph_mod.start_backlog_draft(bg8, project_id=project_id, base_dir=base_dir)
        # Real supply_elicitation, called directly -- standing in for a
        # live draft_start/draft_elicit session (a human or Claude itself
        # reading real project state), not opencode's elicitation-auto.
        elicit8 = backlog_graph_mod.supply_elicitation(
            bg8, config8,
            new_personas=[],
            task_spec_draft={
                "objective_summary": "Drafted with no opencode involved at all -- scenario 14 check 8.",
                "acceptance_criteria": [
                    {"id": "ac-8", "persona_id": "persona-1", "statement": "does the other thing", "classification": "structural"}
                ],
                "confidence": "high",
            },
        )
        task_spec_id8 = elicit8["backlog_entry"]["task_spec_id"]
        cycle8 = harness_supervisor.run_from_backlog_entry(base_dir, project_id, task_spec_id8, run_audit=False)
        if cycle8.get("status") != "run_promoted_no_audit":
            print(f"    FAIL: expected status 'run_promoted_no_audit', got {cycle8}")
            return 1
        if cycle8["backlog_entry"]["task_spec_id"] != task_spec_id8:
            print(f"    FAIL: expected the run to be against {task_spec_id8}, got {cycle8['backlog_entry']['task_spec_id']}")
            return 1
        calls_after = call_log.read_text().count("elicitation-auto") if call_log.exists() else 0
        if calls_after != calls_before:
            print(f"    FAIL: expected elicitation-auto to never be invoked for this run, but call count went "
                  f"{calls_before} -> {calls_after}")
            return 1
        print(f"    ok: run-{cycle8['run_number']} promoted from a directly-drafted backlog entry, "
              f"elicitation-auto never invoked")

        print("PASS: harness_supervisor.run_elicitation_auto() / run_bootstrap_cycle()")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
