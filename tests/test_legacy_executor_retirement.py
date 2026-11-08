"""Legacy runner retirement: no executable lookup or spawned agent in any mode.

These tests intentionally use fake PATH binaries and no external services.
Durable job history and legacy result parsing remain available.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from outer_loop import runtime_guardrails as guards


@pytest.mark.parametrize("mode", ["observe", "strict"])
def test_old_launchers_never_discover_or_spawn(monkeypatch, tmp_path, mode):
    from outer_loop import evaluation_runner, harness_supervisor

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", mode)
    launcher = tmp_path / "opencode"
    launcher.write_text("#!/bin/sh\necho SHOULD_NOT_RUN\n")
    launcher.chmod(0o755)
    (tmp_path / "promptfoo").write_text("SHOULD_NOT_RUN")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.getenv("PATH", ""))

    def forbidden(*a, **kw):
        raise AssertionError("retired executor spawned or discovered")

    monkeypatch.setattr(harness_supervisor.shutil, "which", forbidden)
    monkeypatch.setattr(harness_supervisor.subprocess, "run", forbidden)
    with pytest.raises(guards.RuntimeGuardViolation, match="retired"):
        harness_supervisor._run_opencode(
            "inner-loop-auto", tmp_path, "task",
            profile="worktree-write", timeout=1,
        )
    with pytest.raises(guards.RuntimeGuardViolation, match="retired"):
        evaluation_runner.run_promptfoo_eval(tmp_path)


@pytest.mark.parametrize("mode", ["observe", "strict"])
def test_direct_supervisor_entrypoints_fail_before_state_access(monkeypatch, tmp_path, mode):
    from outer_loop import harness_supervisor

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", mode)

    def forbidden(*a, **kw):
        raise AssertionError("retired supervisor touched factory state")

    monkeypatch.setattr(harness_supervisor.graph_mod, "init_project", forbidden)
    monkeypatch.setattr(harness_supervisor.git_ops, "create_readonly_worktree", forbidden)
    calls = [
        ("run_inner_loop_auto", (tmp_path, "p", 1)),
        ("run_eval_plan_auto", (tmp_path, "p", 1)),
        ("run_northstar_eval_plan_auto", (tmp_path, "p", "a")),
        ("run_elicitation_auto", (tmp_path, "d")),
        ("drive_run_to_outcome", (tmp_path, "p", 1)),
        ("run_audit_only", (tmp_path, "p")),
        ("run_from_backlog_entry", (tmp_path, "p", "t")),
        ("run_bootstrap_cycle", (tmp_path, "p")),
    ]
    for name, args in calls:
        with pytest.raises(guards.RuntimeGuardViolation, match="retired"):
            getattr(harness_supervisor, name)(*args)


@pytest.mark.parametrize("mode", ["observe", "strict"])
def test_queued_legacy_worker_jobs_fail_before_resolution(monkeypatch, tmp_path, mode):
    from outer_loop import job_worker

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", mode)
    for name in job_worker._TARGETS:
        with pytest.raises(guards.RuntimeGuardViolation, match="Retired"):
            job_worker.resolve(name, tmp_path)


@pytest.mark.parametrize("mode", ["observe", "strict"])
def test_mcp_legacy_routes_fail_before_enqueue(monkeypatch, tmp_path, mode):
    from outer_loop import mcp_server

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", mode)

    def must_not_queue(*a, **kw):
        raise AssertionError("retired MCP route queued a worker job")

    monkeypatch.setattr(mcp_server, "_start_job", must_not_queue)
    calls = [
        ("draft_elicit_auto", {"draft_id": "unused"}),
        ("northstar_audit_auto_eval_plan", {"project_id": "x", "audit_id": "y"}),
        ("run_auto_inner_loop", {"project_id": "x", "run_number": 1}),
        ("run_auto_eval_plan", {"project_id": "x", "run_number": 1}),
        ("run_drive", {"project_id": "x", "run_number": 1}),
        ("bootstrap_run_cycle", {"project_id": "x"}),
        ("bootstrap_run_audit", {"project_id": "x"}),
        ("bootstrap_run_from_backlog", {"project_id": "x", "task_spec_id": "t"}),
        ("golden_run", {"project_id": "x"}),
    ]
    for name, kwargs in calls:
        with pytest.raises(guards.RuntimeGuardViolation, match="retired"):
            getattr(mcp_server, name).__wrapped__(**kwargs)


def test_historical_evaluation_json_remains_parseable():
    from outer_loop import evaluation_runner
    assert callable(evaluation_runner._parse_promptfoo_output)


def test_deterministic_factories_remain_addressable():
    from outer_loop import plan_executor, capability_infrastructure
    assert callable(plan_executor.resolve_via_plan)
    assert callable(capability_infrastructure.list_capabilities)


def test_cli_module_compiles_and_imports():
    import py_compile
    from outer_loop import cli
    py_compile.compile(cli.__file__, doraise=True)
    assert cli.app is not None
