"""
Shared runner for both E2E scenarios. Each scenario supplies domain data
(north star, personas, and an elicitation_output -- standing in for what
a human would draft in the two backlog-drafting Claude Desktop chats) and
two small callables that write files into the worktree --
`write_artifact_v1` (deliberately broken) and `write_artifact_v2` (fixed)
-- standing in for a real coding-agent harness (Claude Code, OpenCode,
Codex, ...) actually working the task spec.

Every step here is real: a real temp directory, a real `git init`, real
`git worktree add`, real commits, two real SQLite checkpointers (one per
graph), a real LangGraph interrupt/resume cycle -- twice, once per graph
-- and a real `git merge` on promotion. Two things are faked, for two
different reasons:

  - Elicitation (both await_north_star and await_elicitation) is faked
    because it's *meant* to be manual now -- the scenario's north_star/
    personas/ELICITATION_OUTPUT constants are what a human would have
    drafted across the two backlog-drafting chats before calling
    supply_north_star(...) / supply_elicitation(...). There's no LLM call
    to fake here; this is the actual, intended shape of those steps, not
    a stand-in for something more real.
  - Evaluation is faked because spawning Codex SDK/Claude Agent SDK via
    promptfoo needs credentials and an npm install this script can't
    assume are present. `fake_evaluation_runner` reads the *actual*
    files the fake harness committed into the worktree and judges them
    with real string logic, which is enough to exercise the whole graph
    honestly without that setup.

Spec-delta translation is NOT faked -- both scenarios' v1 is deliberately
broken, so it always drives a real translate_spec_delta LLM call. It
calls the real `get_llm()` from llm.py, so running a scenario does need a
real ANTHROPIC_API_KEY (or whatever OUTER_LOOP_PROVIDER points at) and
does spend a small amount of real API time. That's consistent with what
"agentic" means throughout this design: translate_spec_delta -- the one
step deliberately left automated -- is genuinely agentic, not scripted.

After promotion, `run_golden_check` (on by default) adds one more real
step: capture a GoldenCase (see _golden.py) from this run's own final
task_spec + evaluation findings, then immediately re-run the same
`fake_evaluation_runner` against the same commit in shadow mode and
diff its output against the golden answer it just produced. Since it's
the same deterministic judge scored against the same commit, this must
come back 100% agreement -- any mismatch here is a real bug in capture
or scoring, not a calibration signal, so it fails the scenario loudly
rather than reporting a "disagreement." This step proves the capture/
score plumbing is wired correctly end to end; it deliberately doesn't
exercise real disagreement handling -- see scenario_3_golden_calibration
for synthetic cases built specifically to disagree.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .. import backlog_graph, git_ops
from .. import graph as graph_mod
from . import _golden

_PROVIDER_KEY_ENV = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google": "GOOGLE_API_KEY",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _provider_key_missing(provider: str | None) -> str | None:
    import os

    from ..llm import DEFAULT_PROVIDER

    effective = provider or DEFAULT_PROVIDER
    env_var = _PROVIDER_KEY_ENV.get(effective)
    if env_var and not os.environ.get(env_var):
        return env_var
    return None


def run_scenario(
    *,
    name: str,
    project_id: str,
    north_star: str,
    personas: list[dict],
    elicitation_output: dict,
    write_artifact_v1: Callable[[Path], None],
    write_artifact_v2: Callable[[Path], None],
    fake_evaluation_runner: Callable[[Path], list[dict]],
    harness_used: str = "demo-harness",
    llm_provider: str | None = None,
    llm_model: str | None = None,
    run_golden_check: bool = True,
) -> bool:
    print(f"\n{'=' * 72}\n{name}\n{'=' * 72}")

    # Backlog drafting itself needs no credential -- north_star/personas/
    # elicitation_output are supplied directly. But both scenarios' v1 is
    # deliberately broken, so translate_spec_delta (a real LLM call)
    # always fires on the retry. Skip gracefully rather than fail the
    # suite over that.
    missing_key = _provider_key_missing(llm_provider)
    if missing_key:
        print(f"SKIP: {missing_key} not set (needed for the spec-delta retry step; {llm_provider or 'the default provider'})")
        return True  # skip, don't fail the suite over a missing credential

    base_dir = Path(tempfile.mkdtemp(prefix="outer-loop-scenario-"))
    db_path = str(base_dir / "checkpoints.db")
    try:
        run_checkpointer = graph_mod.build_checkpointer(db_path)
        g = graph_mod.build_graph(run_checkpointer)
        backlog_checkpointer = backlog_graph.build_backlog_checkpointer(db_path)
        bg = backlog_graph.build_backlog_graph(backlog_checkpointer)

        print("[1] project init ...")
        graph_mod.init_project(base_dir, project_id)
        assert (base_dir / "workspace" / project_id / ".git").exists()
        print("    ok: workspace/<project_id>/ is a real git repo")

        print("[2] backlog draft: start_backlog_draft -- pauses at await_north_star (new project) ...")
        result, bconfig = backlog_graph.start_backlog_draft(bg, project_id=project_id, base_dir=base_dir)
        assert backlog_graph.is_paused(result), "expected the backlog graph to pause at await_north_star"
        pending = backlog_graph.pending_request(result)
        assert pending is not None and "instructions" in pending
        print("    ok: paused, waiting for a human-supplied north star")

        print("[3] supply_north_star (stands in for the north-star chat) ...")
        result = backlog_graph.supply_north_star(bg, bconfig, north_star=north_star)
        assert backlog_graph.is_paused(result), "expected the backlog graph to pause at await_elicitation next"
        assert (base_dir / "workspace" / project_id / ".outer_loop" / "north_star.json").exists()
        print("    ok: north_star.json committed; paused at await_elicitation")

        print("[4] supply_elicitation (stands in for the persona+task-spec chat) ...")
        result = backlog_graph.supply_elicitation(
            bg, bconfig, new_personas=personas, task_spec_draft=elicitation_output
        )
        assert not backlog_graph.is_paused(result), "expected the backlog-drafting session to finish here"
        backlog_entry = result["backlog_entry"]
        task_spec_id = backlog_entry["task_spec_id"]
        assert (base_dir / "workspace" / project_id / ".outer_loop" / "backlog" / f"{task_spec_id}.json").exists()
        assert (base_dir / "workspace" / project_id / ".outer_loop" / "personas.json").exists()
        print(f"    ok: backlog entry {task_spec_id} drafted and ready to run")

        print("[5] start_run: selects that backlog entry, cuts worktree, prepare_run, pauses at await_inner_loop ...")
        result, config = graph_mod.start_run(
            g,
            project_id=project_id,
            run_number=1,
            base_dir=base_dir,
            task_spec_id=task_spec_id,
            llm_provider=llm_provider,
            llm_model=llm_model,
            evaluation_runner=fake_evaluation_runner,
            enable_evaluation_plan=False,  # scenarios exercise the legacy direct-evaluate path
        )
        assert graph_mod.is_paused(result), "expected the graph to pause at await_inner_loop"
        state = g.get_state(config).values
        worktree_path = Path(state["worktree_path"])
        assert (worktree_path / ".outer_loop" / "task_spec.json").exists()
        assert (worktree_path / ".outer_loop" / "promptfoo.config.yaml").exists()
        assert (worktree_path / ".outer_loop" / "run_meta.json").exists()
        print(f"    ok: task_spec.json + promptfoo.config.yaml + run_meta.json committed in {worktree_path.name}")

        print("[6] first harness pass (deliberately broken v1) ...")
        write_artifact_v1(worktree_path)
        commit_sha = git_ops.commit_all(worktree_path, "harness: v1 attempt")
        submission = {
            "harness_used": harness_used,
            "commit_sha": commit_sha,
            "inner_loop_gate_status": "passed",
            "submitted_at": _now(),
        }
        result = graph_mod.resume_run(g, config, submission)
        state = g.get_state(config).values

        if graph_mod.is_paused(result):
            print("    ok: v1 failed evaluation -> structural spec delta -> paused again, same run")
            assert state["task_spec"]["version"] == 2
        elif state.get("outcome") == "escalated":
            print(f"    FAIL: escalated after v1 -- {state.get('escalation')}")
            return False
        else:
            print("    note: v1 passed on the first try (fake evaluator was more lenient than expected)")

        if graph_mod.is_paused(result):
            print("[7] restart-persistence check ...")
            del run_checkpointer, g  # simulate a process restart -- nothing kept in memory
            run_checkpointer = graph_mod.build_checkpointer(db_path)
            g = graph_mod.build_graph(run_checkpointer)
            restored = g.get_state(config).values
            assert restored["task_spec"]["version"] == 2
            print("    ok: rebuilt graph/checkpointer from disk, task_spec v2 still there")

            print("[8] second harness pass (fixed v2) ...")
            write_artifact_v2(worktree_path)
            commit_sha = git_ops.commit_all(worktree_path, "harness: v2 fix")
            submission = {
                "harness_used": harness_used,
                "commit_sha": commit_sha,
                "inner_loop_gate_status": "passed",
                "submitted_at": _now(),
            }
            result = graph_mod.resume_run(g, config, submission)
            state = g.get_state(config).values

        if state.get("outcome") != "promoted":
            print(f"    FAIL: expected outcome 'promoted', got {state.get('outcome')!r} / {state.get('escalation')}")
            return False

        print("[9] promote ...")
        workspace_path = base_dir / "workspace" / project_id
        log = git_ops.run_git(["log", "--oneline", "-3"], cwd=workspace_path)
        assert state["run_branch"] in git_ops.run_git(["branch", "--merged", "master"], cwd=workspace_path)
        print(f"    ok: {state['run_branch']} merged into master")
        print(f"    master log:\n      " + "\n      ".join(log.splitlines()))

        if run_golden_check:
            print("[10] golden-run check (minimal scaffold -- see blueprint §6.3) ...")
            commit_sha = state["promoted_commit_sha"]
            golden_case = _golden.capture_golden_case(
                case_id=f"golden-{project_id}-run{state['run_number']}-{commit_sha[:7]}",
                source_commit=commit_sha,
                task_spec=state["task_spec"],
                findings=state["evaluation_findings"],
            )
            report = _golden.score_golden_cases([(golden_case, worktree_path, fake_evaluation_runner)])
            _golden.print_score_report(report, label=f"{name} golden check")
            if report["agreed"] != report["total"]:
                print(
                    f"    FAIL: golden check disagreed with the very evaluator that produced its own "
                    f"golden answer ({report['agreed']}/{report['total']}) -- a capture or scoring bug, "
                    f"not a real calibration finding"
                )
                return False
            print(f"    ok: golden case captured and reproduced deterministically ({report['agreed']}/{report['total']} criteria)")

        print(f"PASS: {name}")
        return True
    finally:
        shutil.rmtree(base_dir, ignore_errors=True)
