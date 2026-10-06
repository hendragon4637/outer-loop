"""
Scenario 5: harness_supervisor.py, exercised against a fake `opencode`
stand-in script on PATH -- same "fake harness" spirit as scenarios 1 &
2 (a real worktree, a real git history, a fake coding-agent process
standing in for a real credentialed one), applied to the supervisor
that replaces the copy-paste hand-off instead of to the graph directly.

Covers, for real (no LLM/API credentials, no real opencode, no real
systemd-run -- see sandbox.py's own fallback for why that's fine here):

  [1] _extract_final_json()'s parsing, against both a bare fenced block
      and a newline-delimited-JSON-event stream with the block buried
      in a "text" field -- the two shapes its own docstring says it has
      to handle without knowing in advance which one a real opencode
      gives it.
  [2] run_inner_loop_auto() end to end: a fake `opencode --agent
      inner-loop-auto` that actually writes a Makefile/AGENTS.md and
      commits them into the worktree it's pointed at (exactly what a
      real inner-loop-auto harness owes back), then prints the required
      JSON report -- the supervisor derives commit_sha independently via
      git (not from the report), calls resume_run, and the graph
      actually advances (check_precondition -> evaluate -> promote,
      using a canned fake evaluator injected the same way scenarios 1 &
      2 avoid a real promptfoo/API call).
  [3] The "blocked" path: a fake harness that reports status=blocked
      raises SupervisorError rather than being treated as done.
  [4] The precondition guard: calling run_eval_plan_auto against a run
      that isn't paused at await_evaluation_plan raises SupervisorError
      rather than doing anything -- checked directly against [2]'s own
      already-finished run, so this needs no separate fixture.

Not covered here (a further, deliberate scoping decision, not an
oversight): a full await_evaluation_plan/await_northstar_plan happy
path -- that needs its own precondition-passing worktree, which [2]
already builds one of at real cost; a second one for eval-plan alone
wasn't judged worth this scenario's own runtime for what it would add
on top of [4]'s already-real precondition check.

Run:  python -m outer_loop.scenarios.scenario_5_harness_supervisor
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

from .. import git_ops, graph as graph_mod, harness_supervisor


_FAKE_PROMPTFOO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    # Stands in for the real `promptfoo` CLI -- harness_supervisor.py's
    # resume_run() call rebuilds a fresh, minimal config (same "no
    # evaluation_runner= carried across separate calls" shape cli.py's
    # own run_resume command already has), so evaluate() always reaches
    # the real evaluation_runner.run_promptfoo_eval, which shells out to
    # a binary literally named `promptfoo` on PATH -- this is that
    # binary, for this scenario's one fixture criterion only.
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

    if agent == "inner-loop-auto" and os.environ.get("SCENARIO5_BLOCKED") == "1":
        report = {"status": "blocked", "inner_loop_gate_status": "failed",
                   "commit_sha": None, "summary": "fake: genuinely ambiguous criterion", "test_passed": None}
    elif agent == "inner-loop-auto":
        with open(f"{worktree}/Makefile", "w") as f:
            f.write("install:\\n\\t@true\\nrun:\\n\\t@true\\ntest:\\n\\t@true\\nready:\\n\\t@true\\nstop:\\n\\t@true\\n")
        with open(f"{worktree}/AGENTS.md", "w") as f:
            f.write("# fake project\\nBuilt by scenario_5's fake opencode stand-in.\\n")
        subprocess.run(["git", "add", "Makefile", "AGENTS.md"], cwd=worktree, check=True)
        subprocess.run(["git", "-c", "user.email=x@x", "-c", "user.name=x",
                         "commit", "-m", "fake inner-loop-auto work"], cwd=worktree, check=True)
        report = {"status": "done", "inner_loop_gate_status": "passed",
                  "commit_sha": "ignored-by-supervisor", "summary": "did the fake thing", "test_passed": True}
    else:
        report = {"source_commit": "deadbeef", "criteria": [], "unresolved": []}

    print("some narrative opencode-ish output first")
    print(json.dumps({"type": "message", "text": "```json\\n" + json.dumps(report) + "\\n```"}))
    """
)


def main() -> int:
    print(f"\n{'=' * 72}\nharness_supervisor.py, against a fake opencode stand-in\n{'=' * 72}")

    print("[1] _extract_final_json() parses both shapes it has to handle ...")
    bare = "preamble text\n```json\n" + json.dumps({"a": 1}) + "\n```\ntrailer"
    if harness_supervisor._extract_final_json(bare) != {"a": 1}:
        print("    FAIL: bare fenced block not parsed")
        return 1
    event_stream = json.dumps({"type": "message", "text": "```json\n" + json.dumps({"b": 2}) + "\n```"})
    if harness_supervisor._extract_final_json(event_stream) != {"b": 2}:
        print("    FAIL: event-stream-embedded block not parsed")
        return 1
    print("    ok: both shapes parse to the right dict")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario5-"))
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
    project_id = "scenario5-proj"
    try:
        print("[2] run_inner_loop_auto() end to end against a real worktree ...")
        git_ops.init_project(base_dir, project_id)
        workspace = base_dir / "workspace" / project_id
        backlog_entry = {
            "task_spec_id": "task-1",
            "objective_summary": "scenario 5 fixture task",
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
            enable_evaluation_plan=False,
        )
        if not graph_mod.is_paused(result):
            print("    FAIL: expected the fresh run to pause at await_inner_loop")
            return 1

        final = harness_supervisor.run_inner_loop_auto(base_dir, project_id, 1)
        outcome = final.get("outcome")
        if outcome != "promoted":
            print(f"    FAIL: expected outcome 'promoted' after resume, got {outcome!r} -- full state: {final}")
            return 1
        print("    ok: fake harness's own commit + independently-derived commit_sha -> resume_run -> promoted")

        print("[3] a harness that reports blocked raises SupervisorError, not a resume ...")
        git_ops.write_and_commit_outer_loop_files(
            workspace, {"backlog/task-2.json": git_ops.dump_json({**backlog_entry, "task_spec_id": "task-2"})},
            message="seed second backlog entry",
        )
        result2, _config2 = graph_mod.start_run(
            graph, project_id=project_id, run_number=2, base_dir=base_dir, task_spec_id="task-2",
            enable_evaluation_plan=False,
        )
        if not graph_mod.is_paused(result2):
            print("    FAIL: expected run 2 to pause at await_inner_loop too")
            return 1
        os.environ["SCENARIO5_BLOCKED"] = "1"
        try:
            harness_supervisor.run_inner_loop_auto(base_dir, project_id, 2)
            print("    FAIL: expected SupervisorError for a blocked report")
            return 1
        except harness_supervisor.SupervisorError as exc:
            if "blocked" not in str(exc):
                print(f"    FAIL: SupervisorError raised for the wrong reason: {exc}")
                return 1
            print("    ok: a blocked report raises SupervisorError instead of being resumed as done")
        finally:
            os.environ.pop("SCENARIO5_BLOCKED", None)

        print("[4] calling run_eval_plan_auto against a run that already finished raises SupervisorError ...")
        try:
            harness_supervisor.run_eval_plan_auto(base_dir, project_id, 1)
            print("    FAIL: expected SupervisorError -- run 1 is already finished, not paused at await_evaluation_plan")
            return 1
        except harness_supervisor.SupervisorError:
            print("    ok: precondition guard correctly refuses a mismatched pause point")

        print("PASS: harness_supervisor.py")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
