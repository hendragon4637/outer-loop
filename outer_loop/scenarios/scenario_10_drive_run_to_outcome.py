"""
Scenario 10: harness_supervisor.drive_run_to_outcome(), against the same
fake `opencode` stand-in spirit as scenario 5 -- a real worktree, a real
git history, a fake coding-agent process standing in for a real
credentialed one -- applied to the driver that chains
run_inner_loop_auto/run_eval_plan_auto across a run's pauses instead of
resolving exactly one pause per call.

Covers, for real (no LLM/API credentials, no real opencode, no real
systemd-run):

  [1] The full happy path, with the evaluation-plan stage ON (scenario 5
      never turns it on -- see its own "not covered here" note): a fresh
      run pauses at await_inner_loop, drive_run_to_outcome resolves it,
      lands at await_evaluation_plan, resolves that too (an empty
      compiled plan -- "run a full agentic pass on everything", same as
      eval_plan_auto_run.txt documents), and the fake promptfoo's always-
      passing result promotes the run -- all from one drive_run_to_outcome
      call, attempts == 1.
  [2] The retry-budget-already-spent path: max_retries=0 against a run
      freshly paused at await_inner_loop stops immediately with
      status="stopped" *without ever invoking the fake harness at all* --
      the budget check happens before the call, not after it fails.
  [3] The harness-declines path: a fake opencode that always reports
      status=blocked raises SupervisorError inside run_inner_loop_auto;
      drive_run_to_outcome turns that into a clean
      {"status": "stopped", "reason": ...} return (attempts=1) rather
      than letting the exception escape -- the run is left paused,
      untouched, exactly where a human would find it after one manual
      attempt.
  [4] The already-finished no-op: calling drive_run_to_outcome again on
      [1]'s now-promoted run returns {"status": "finished", ...,
      "attempts": 0} immediately, without touching the fake harness --
      driving a finished run is a safe no-op, not an error.

Not covered here (a further, deliberate scoping decision, matching
scenario 5's own discipline around what needs real LLM credentials):
a budget genuinely spent across multiple *real* translate_spec_delta
retry cycles -- every retry cycle the graph itself produces goes through
translate_spec_delta, which makes a real LLM call (see llm.py), and
nothing in this codebase's test scenarios stubs that out. [2] tests the
same budget-enforcement code path (the `attempts >= max_retries` check)
without needing a retry to actually happen first, which is what actually
matters for coverage here.

Run:  python -m outer_loop.scenarios.scenario_10_drive_run_to_outcome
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

from .. import git_ops, graph as graph_mod, harness_supervisor


_FAKE_PROMPTFOO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    # Same stand-in role as scenario 5's -- always reports a pass.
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

    if agent == "inner-loop-auto" and os.environ.get("SCENARIO10_BLOCKED") == "1":
        report = {"status": "blocked", "inner_loop_gate_status": "failed",
                   "commit_sha": None, "summary": "fake: genuinely ambiguous criterion", "test_passed": None}
    elif agent == "inner-loop-auto":
        with open(f"{worktree}/Makefile", "w") as f:
            f.write("install:\\n\\t@true\\nrun:\\n\\t@true\\ntest:\\n\\t@true\\nready:\\n\\t@true\\nstop:\\n\\t@true\\n")
        with open(f"{worktree}/AGENTS.md", "w") as f:
            f.write("# fake project\\nBuilt by scenario_10's fake opencode stand-in.\\n")
        subprocess.run(["git", "add", "Makefile", "AGENTS.md"], cwd=worktree, check=True)
        subprocess.run(["git", "-c", "user.email=x@x", "-c", "user.name=x",
                         "commit", "-m", "fake inner-loop-auto work"], cwd=worktree, check=True)
        report = {"status": "done", "inner_loop_gate_status": "passed",
                  "commit_sha": "ignored-by-supervisor", "summary": "did the fake thing", "test_passed": True}
    else:
        # eval-plan-auto-run (or -northstar, unused here): an empty plan --
        # "run a full agentic pass on everything", the documented,
        # perfectly valid degenerate case.
        report = {"source_commit": "deadbeef", "criteria": [], "unresolved": []}

    print("some narrative opencode-ish output first")
    print(json.dumps({"type": "message", "text": "```json\\n" + json.dumps(report) + "\\n```"}))
    """
)


def main() -> int:
    print(f"\n{'=' * 72}\ndrive_run_to_outcome(), against a fake opencode stand-in\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario10-"))
    fake_bin = tmp / "fakebin"
    fake_bin.mkdir()
    opencode_path = fake_bin / "opencode"
    opencode_path.write_text(_FAKE_OPENCODE)
    opencode_path.chmod(opencode_path.stat().st_mode | stat.S_IEXEC)
    promptfoo_path = fake_bin / "promptfoo"
    promptfoo_path.write_text(_FAKE_PROMPTFOO)
    promptfoo_path.chmod(promptfoo_path.stat().st_mode | stat.S_IEXEC)
    os.environ["PATH"] = f"{fake_bin}:{os.environ['PATH']}"
    os.environ["OUTER_LOOP_SANDBOX_DISABLED"] = "1"  # this container has no reachable systemd anyway -- explicit here

    base_dir = tmp / "home"
    project_id = "scenario10-proj"
    try:
        print("[1] drive_run_to_outcome() end to end, evaluation-plan stage ON, one call ...")
        git_ops.init_project(base_dir, project_id)
        workspace = base_dir / "workspace" / project_id
        backlog_entry = {
            "task_spec_id": "task-1",
            "objective_summary": "scenario 10 fixture task",
            "acceptance_criteria": [
                {"id": "ac-1", "persona_id": "persona-1", "statement": "does the thing", "classification": "structural"}
            ],
            "confidence": "high",
            "created_at": "2026-01-01T00:00:00+00:00",
        }
        git_ops.write_and_commit_outer_loop_files(
            workspace, {"backlog/task-1.json": git_ops.dump_json(backlog_entry)}, message="seed backlog entry"
        )

        graph = graph_mod.build_graph(graph_mod.build_checkpointer(str(base_dir / "checkpoints.db")))
        result, _config = graph_mod.start_run(
            graph, project_id=project_id, run_number=1, base_dir=base_dir, task_spec_id="task-1",
            enable_evaluation_plan=True,
        )
        if not graph_mod.is_paused(result):
            print("    FAIL: expected the fresh run to pause at await_inner_loop")
            return 1

        outcome = harness_supervisor.drive_run_to_outcome(base_dir, project_id, 1, max_retries=3)
        if outcome != {"status": "finished", "outcome": "promoted", "attempts": 1}:
            print(f"    FAIL: expected a one-attempt promotion, got {outcome}")
            return 1
        print("    ok: await_inner_loop -> await_evaluation_plan -> promoted, all from one call")

        print("[2] max_retries=0 against a fresh await_inner_loop pause stops before calling the harness ...")
        git_ops.write_and_commit_outer_loop_files(
            workspace, {"backlog/task-2.json": git_ops.dump_json({**backlog_entry, "task_spec_id": "task-2"})},
            message="seed second backlog entry",
        )
        result2, _config2 = graph_mod.start_run(
            graph, project_id=project_id, run_number=2, base_dir=base_dir, task_spec_id="task-2",
            enable_evaluation_plan=True,
        )
        if not graph_mod.is_paused(result2):
            print("    FAIL: expected run 2 to pause at await_inner_loop too")
            return 1
        outcome2 = harness_supervisor.drive_run_to_outcome(base_dir, project_id, 2, max_retries=0)
        if outcome2.get("status") != "stopped" or outcome2.get("attempts") != 0:
            print(f"    FAIL: expected an immediate stop with attempts=0, got {outcome2}")
            return 1
        print("    ok: budget-exhausted stop happens before any harness call, run left paused")

        print("[3] a harness that always reports blocked stops cleanly instead of raising ...")
        os.environ["SCENARIO10_BLOCKED"] = "1"
        try:
            outcome3 = harness_supervisor.drive_run_to_outcome(base_dir, project_id, 2, max_retries=3)
        finally:
            os.environ.pop("SCENARIO10_BLOCKED", None)
        if outcome3.get("status") != "stopped" or "blocked" not in outcome3.get("reason", ""):
            print(f"    FAIL: expected a clean 'blocked' stop, got {outcome3}")
            return 1
        if outcome3.get("attempts") != 1 or outcome3.get("paused_at") != "await_inner_loop":
            print(f"    FAIL: expected attempts=1, paused_at=await_inner_loop, got {outcome3}")
            return 1
        print("    ok: SupervisorError from the harness call becomes a clean stop, not an exception")

        print("[4] driving an already-finished run is a safe no-op ...")
        outcome4 = harness_supervisor.drive_run_to_outcome(base_dir, project_id, 1, max_retries=3)
        if outcome4 != {"status": "finished", "outcome": "promoted", "attempts": 0}:
            print(f"    FAIL: expected a no-op finished result, got {outcome4}")
            return 1
        print("    ok: re-driving a promoted run doesn't touch the harness")

        print("PASS: harness_supervisor.drive_run_to_outcome")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
