"""
Scenario 8: status.get_backlog_kanban()/describe_backlog_kanban(), against
four backlog entries in all four real lifecycle states -- todo,
in_progress, done, failed -- built with real git/graph operations, no
mocked graph.get_state.

Cheapest-real-path choices, deliberate:
  - "done" needs a real promote, which needs evaluate() to actually run
    -- same fake-`promptfoo`-on-PATH trick scenario 5 already uses (no
    opencode needed here at all: this scenario writes the harness's
    Makefile/AGENTS.md/commit directly, the same shortcut scenario 5's
    own fake opencode script takes internally).
  - "failed" needs an escalation, cheapest via the tamper-detection path
    (git_ops.verify_outer_loop_untampered) -- it fires inside
    check_precondition, before any LLM call, unlike a real structural-
    precondition-failure escalation which would need translate_spec_
    delta's real LLM call first. A rogue commit touching .outer_loop/
    directly (bypassing write_and_commit_outer_loop_files, simulating a
    misbehaving harness) is all it takes.
  - "todo" and "in_progress" need no LLM/promptfoo at all -- a backlog
    entry with no run, and a run left paused at await_inner_loop, are
    both free.

Covers, for real:
  [1] get_backlog_kanban() buckets all four entries into the right
      column, using each run's own run_meta.json (not task_spec.json,
      whose backlog_id disappears after a spec-delta retry -- see
      status.py's own module-level comment on why) as the join key.
  [2] An entry's "runs" list carries the right run_number/status, and
      "latest_run_number" matches the column it landed in.
  [3] describe_backlog_kanban() produces one line per bucketed entry,
      not just a header, and mentions each entry's task_spec_id.

Run:  python -m outer_loop.scenarios.scenario_8_backlog_kanban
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

from .. import git_ops, graph as graph_mod, status as status_mod


_FAKE_PROMPTFOO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    # Same stand-in as scenario 5's -- see its own comment for why
    # resume_run's fresh config never carries an injected evaluation_runner
    # across a separate resume call, so evaluate() really does shell out to
    # a binary literally named `promptfoo` on PATH.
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


def _seed_backlog_entry(workspace_path: Path, task_spec_id: str, objective_summary: str) -> None:
    entry = {
        "task_spec_id": task_spec_id,
        "objective_summary": objective_summary,
        "acceptance_criteria": [
            {"id": "ac-1", "persona_id": "persona-1", "statement": "does the thing", "classification": "structural"}
        ],
        "confidence": "high",
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    git_ops.write_and_commit_outer_loop_files(
        workspace_path, {f"backlog/{task_spec_id}.json": git_ops.dump_json(entry)}, message=f"seed {task_spec_id}"
    )


def main() -> int:
    print(f"\n{'=' * 72}\nstatus.get_backlog_kanban()\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario8-"))
    fake_bin = tmp / "fakebin"
    fake_bin.mkdir()
    promptfoo_path = fake_bin / "promptfoo"
    promptfoo_path.write_text(_FAKE_PROMPTFOO)
    promptfoo_path.chmod(promptfoo_path.stat().st_mode | stat.S_IEXEC)
    os.environ["PATH"] = f"{fake_bin}:{os.environ['PATH']}"
    os.environ["OUTER_LOOP_SANDBOX_DISABLED"] = "1"

    base_dir = tmp / "home"
    project_id = "scenario8-proj"
    try:
        workspace_path = git_ops.init_project(base_dir, project_id)
        for tsid, summary in [
            ("task-todo", "never started"),
            ("task-in-progress", "started, still with the harness"),
            ("task-done", "started, promoted"),
            ("task-failed", "started, tampered with -> escalated"),
        ]:
            _seed_backlog_entry(workspace_path, tsid, summary)

        graph = graph_mod.build_graph(graph_mod.build_checkpointer(str(base_dir / "checkpoints.db")))

        print("[setup] task-in-progress: start_run, leave paused at await_inner_loop ...")
        result_ip, config_ip = graph_mod.start_run(
            graph, project_id=project_id, run_number=1, base_dir=base_dir, task_spec_id="task-in-progress",
            enable_evaluation_plan=False,
        )
        if not graph_mod.is_paused(result_ip):
            print("    FAIL: expected task-in-progress's run to pause at await_inner_loop")
            return 1

        print("[setup] task-done: start_run, real Makefile/AGENTS.md commit, resume_run -> promote ...")
        result_done, config_done = graph_mod.start_run(
            graph, project_id=project_id, run_number=2, base_dir=base_dir, task_spec_id="task-done",
            enable_evaluation_plan=False,
        )
        worktree_done = Path(graph.get_state(config_done).values["worktree_path"])
        (worktree_done / "Makefile").write_text("install:\n\t@true\nrun:\n\t@true\ntest:\n\t@true\nready:\n\t@true\nstop:\n\t@true\n")
        (worktree_done / "AGENTS.md").write_text("# fixture\n")
        subprocess.run(["git", "add", "Makefile", "AGENTS.md"], cwd=worktree_done, check=True)
        subprocess.run(["git", "-c", "user.email=x@x", "-c", "user.name=x", "commit", "-m", "harness work"], cwd=worktree_done, check=True)
        final_done = graph_mod.resume_run(graph, config_done, {
            "harness_used": "fixture", "commit_sha": git_ops.get_commit_sha(worktree_done),
            "inner_loop_gate_status": "passed", "submitted_at": "2026-01-01T00:00:00+00:00",
        })
        if final_done.get("outcome") != "promoted":
            print(f"    FAIL: expected task-done's run to promote, got {final_done}")
            return 1

        print("[setup] task-failed: start_run, rogue commit under .outer_loop/, resume_run -> tamper escalation ...")
        result_failed, config_failed = graph_mod.start_run(
            graph, project_id=project_id, run_number=3, base_dir=base_dir, task_spec_id="task-failed",
            enable_evaluation_plan=False,
        )
        worktree_failed = Path(graph.get_state(config_failed).values["worktree_path"])
        # A rogue harness deliberately bypassing the soft read-only guard
        # (chmod) -- the hard guard (tamper detection) must still catch it.
        # (Upstream runs this scenario as root, where the soft guard never
        # bites; here we simulate the bypass explicitly.)
        import os as _os
        import stat as _stat
        _os.chmod(worktree_failed / git_ops.OUTER_LOOP_DIR, _stat.S_IRWXU)
        (worktree_failed / git_ops.OUTER_LOOP_DIR / "rogue.txt").write_text("a harness should never write here directly\n")
        subprocess.run(["git", "add", f"{git_ops.OUTER_LOOP_DIR}/rogue.txt"], cwd=worktree_failed, check=True)
        subprocess.run(["git", "-c", "user.email=x@x", "-c", "user.name=x", "commit", "-m", "rogue commit"], cwd=worktree_failed, check=True)
        final_failed = graph_mod.resume_run(graph, config_failed, {
            "harness_used": "fixture", "commit_sha": git_ops.get_commit_sha(worktree_failed),
            "inner_loop_gate_status": "passed", "submitted_at": "2026-01-01T00:00:00+00:00",
        })
        if final_failed.get("outcome") != "escalated":
            print(f"    FAIL: expected task-failed's run to escalate (tamper), got {final_failed}")
            return 1
        if (final_failed.get("escalation") or {}).get("trigger_reason") != "outer_loop_directory_tamper":
            print(f"    FAIL: expected trigger_reason=outer_loop_directory_tamper, got {final_failed.get('escalation')}")
            return 1
        print("    ok: all three runs reached their intended real state (in_progress / promoted / escalated)")

        print("[1]+[2] get_backlog_kanban() buckets all four entries correctly ...")
        kanban = status_mod.get_backlog_kanban(base_dir, project_id)
        columns = kanban["columns"]

        def _ids(col):
            return {c["task_spec_id"] for c in columns[col]}

        if _ids("todo") != {"task-todo"}:
            print(f"    FAIL: todo column: expected {{'task-todo'}}, got {_ids('todo')}")
            return 1
        if _ids("in_progress") != {"task-in-progress"}:
            print(f"    FAIL: in_progress column: expected {{'task-in-progress'}}, got {_ids('in_progress')}")
            return 1
        if _ids("done") != {"task-done"}:
            print(f"    FAIL: done column: expected {{'task-done'}}, got {_ids('done')}")
            return 1
        if _ids("failed") != {"task-failed"}:
            print(f"    FAIL: failed column: expected {{'task-failed'}}, got {_ids('failed')}")
            return 1

        done_card = columns["done"][0]
        if done_card["latest_run_number"] != 2 or done_card["runs"] != [{"run_number": 2, "status": "done", "started_at": done_card["runs"][0]["started_at"]}]:
            print(f"    FAIL: unexpected done_card shape: {done_card}")
            return 1
        todo_card = columns["todo"][0]
        if todo_card["latest_run_number"] is not None or todo_card["runs"] != []:
            print(f"    FAIL: expected task-todo to have no runs at all, got {todo_card}")
            return 1
        print("    ok: all four columns correct, run lists shaped as expected")

        print("[3] describe_backlog_kanban() mentions every bucketed entry ...")
        text = status_mod.describe_backlog_kanban(kanban)
        for tsid in ("task-todo", "task-in-progress", "task-done", "task-failed"):
            if tsid not in text:
                print(f"    FAIL: {tsid!r} missing from the rendered kanban text:\n{text}")
                return 1
        print("    ok: every entry mentioned in the rendered text")

        print("PASS: status.get_backlog_kanban()")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
