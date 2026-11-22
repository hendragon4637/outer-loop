"""Goal delegation v1: no Claude API/Plannotator calls, isolated file fixtures."""
from __future__ import annotations

import json
from pathlib import Path
import pwd
import subprocess

import pytest

from outer_loop import goal_delegation_v1 as goal
from outer_loop import executor_vnext as executor
from outer_loop import principal_contract_vnext as principal


REPORT_LINE = 'OUTER_LOOP_REPORT: {"status":"COMPLETE","head_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","tests":{"command":"make test","summary":"Ran 8 tests OK"}}'

def approved_contract(run="run-1", thread="thread-123"):
    return {
        "schema_version": goal.SCHEMA,
        "north_star_ref": "project:demo/northstar-v1",
        "north_star_sha256": "a" * 64,
        "task_spec_ref": "project:demo/task-42",
        "task_spec_sha256": "b" * 64,
        "manifest_version": "manifest-v3",
        "manifest_sha256": "c" * 64,
        "approval_ref": "plannotator:approved-42",
        "thread_id": thread,
        "run_id": run,
        "acceptance_criteria": ["pytest -q tests/test_api.py exits zero",
                                "Changed worktree HEAD and generated artifacts are documented"],
        "evidence_requirements": ["Record pytest exit code and full output",
                                  "Record commit SHA and relevant evidence files"],
    }


def test_goal_schema_bindings_and_deterministic_hash():
    data = approved_contract()
    validated = goal.validate_goal_contract(data, thread_id="thread-123",
                                            run_id="run-1", max_turns=15, timeout_s=900)
    cond = goal.build_goal_condition(validated, max_turns=15, timeout_s=900)
    assert cond.startswith("Implement delegated run run-1")
    assert "North Star" in cond and "Task spec" in cond
    assert "Owner approval reference" in cond and "15 turns" in cond
    assert "INCOMPLETE" in cond and "independent external review" in cond
    assert len(cond) <= 4000
    assert goal.contract_sha256(validated) == goal.contract_sha256(dict(reversed(list(data.items()))))


@pytest.mark.parametrize("field,bad", [
    ("schema_version", "unrecognized"),
    ("manifest_sha256", "bad"),
    ("task_spec_sha256", "f" * 63),
    ("north_star_ref", "../escape"),
    ("approval_ref", "contains newline\nbad"),
    ("run_id", "run-2"),
    ("thread_id", "other-thread"),
    ("acceptance_criteria", []),
    ("evidence_requirements", []),
    ("acceptance_criteria", ["duplicate", "duplicate"]),
])
def test_goal_rejects_untrusted_or_incomplete_contracts(field, bad):
    data = approved_contract()
    data[field] = bad
    with pytest.raises(ValueError):
        goal.validate_goal_contract(data, thread_id="thread-123",
                                    run_id="run-1", max_turns=10, timeout_s=900)


def test_goal_rejects_unknown_fields_and_overlong_condition():
    data = approved_contract()
    data["unknown"] = "cannot be silently ignored"
    with pytest.raises(ValueError, match="missing or unknown"):
        goal.validate_goal_contract(data, thread_id="thread-123",
                                    run_id="run-1", max_turns=10, timeout_s=900)
    data = approved_contract()
    data["acceptance_criteria"] = [str(i) + "A" * 178 for i in range(12)]
    data["evidence_requirements"] = [str(i) + "B" * 178 for i in range(10)]
    validated = goal.validate_goal_contract(data, thread_id="thread-123",
                                            run_id="run-1", max_turns=10, timeout_s=900)
    with pytest.raises(ValueError, match="4000"):
        goal.build_goal_condition(validated, max_turns=10, timeout_s=900)


def test_version_check_does_not_start_claude_model(monkeypatch):
    calls = []
    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout="2.1.269 (Claude Code)")
    monkeypatch.setattr(goal.subprocess, "run", fake_run)
    assert goal.claude_goal_version("/usr/bin/claude") == "2.1.269"
    assert calls == [["/usr/bin/claude", "--version"]]
    def old_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout="2.1.138")
    monkeypatch.setattr(goal.subprocess, "run", old_run)
    with pytest.raises(RuntimeError, match="2.1.139"):
        goal.claude_goal_version("claude")


def test_full_goal_run_uses_slash_goal_and_stores_bounded_evidence(tmp_path, monkeypatch):
    root = tmp_path / "worktrees" / "demo" / "run-1"
    root.mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1", "1")
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    monkeypatch.setattr(executor, "ensure_account", lambda: None)
    monkeypatch.setattr(goal, "claude_goal_version", lambda binary: "2.1.269")
    calls = []
    def fake_execute(command, cwd, events, timeout_s):
        calls.append((command, cwd, events, timeout_s))
        events.write_text('{"type":"result","result":"Synthetic executor done"}\n')
        return {"exit_code": 0, "session_id": "session-abc123", "result": "Synthetic self-done\n" + REPORT_LINE,
                "is_error": False, "event_bytes": 54, "truncated": False}
    monkeypatch.setattr(executor, "_run_claude", fake_execute)
    monkeypatch.setattr(executor, "worktree_state", lambda ws: ("a" * 40, False))
    monkeypatch.setattr(executor, "trusted_make_test", lambda ws, sha, **k: {"pass": True, "tests_run": 8, "returncode": 0})
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT", "1")
    c = approved_contract()
    result = executor.execute_job(
        base_dir=tmp_path, project_id="demo", run_id="run-1",
        target="run-1", task="Implement test change", thread_id="thread-123",
        timeout_s=900, max_turns=12, publish=False, goal_contract=c)
    assert result["status"] == "SELF_EVALUATED_PASS"
    assert result["goal_verdict"] == "UNVERIFIED"
    assert result["independent_review_proven"] is False
    assert result["goal_native_invoked"] is True
    command, cwd, events, timeout = calls[0]
    assert command[1] == "-p"
    assert command[2].startswith("/goal Implement delegated run run-1")
    assert "--append-system-prompt-file" in command
    instructions = Path(command[command.index("--append-system-prompt-file") + 1])
    assert instructions.is_file()
    appended = instructions.read_text()
    assert "Implement test change" in appended
    assert "north_star_ref" in appended
    assert cwd == root
    evidence_dir = tmp_path / "executor-evidence" / "demo" / "run-1"
    data = json.loads((evidence_dir / "goal-contract.json").read_text())
    assert data["manifest_sha256"] == "c" * 64
    receipt = json.loads((evidence_dir / "task.json").read_text())
    assert receipt["goal_contract_sha256"] == goal.contract_sha256(data)
    assert (evidence_dir / "goal-condition.txt").is_file()


def test_goal_flag_fails_closed_for_missing_contract_sandbox_and_resume(tmp_path, monkeypatch):
    (tmp_path / "worktrees" / "demo" / "run-1").mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1", "1")
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    args = dict(project_id="demo", run_id="run-1", target="run-1",
                task="Simple task", thread_id="thread-123")
    with pytest.raises(ValueError, match="goal contract required"):
        executor.enqueue(tmp_path, **args)
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
    with pytest.raises(RuntimeError, match="disabled factory sandbox"):
        executor.enqueue(tmp_path, goal_contract=approved_contract(), **args)
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    with pytest.raises(ValueError, match="resume contract"):
        executor.enqueue(tmp_path, goal_contract=approved_contract(),
                         resume_session_id="session-abcdef", **args)


def test_legacy_path_keeps_existing_dispatch_when_goal_mode_disabled(tmp_path, monkeypatch):
    (tmp_path / "worktrees" / "demo" / "run-1").mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.delenv("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1", raising=False)
    monkeypatch.setattr(executor.jobstore, "list_jobs", lambda *a, **k: [])
    captured = {}
    def fake_enqueue(base, tool, args, *, key, max_attempts):
        captured.update(args)
        return {"job_id": "j-1", "status": "queued"}
    monkeypatch.setattr(executor.jobstore, "enqueue", fake_enqueue)
    output = executor.enqueue(tmp_path, project_id="demo", run_id="run-1",
                              target="run-1", task="Legacy task",
                              thread_id="thread-123")
    assert output["job_id"] == "j-1"
    assert "goal_contract" not in captured
    with pytest.raises(RuntimeError, match="disabled"):
        executor.enqueue(tmp_path, project_id="demo", run_id="run-1",
                         target="run-1", task="Legacy task",
                         thread_id="thread-123", goal_contract=approved_contract())


def test_goal_mode_binds_durable_job_idempotently(tmp_path, monkeypatch):
    (tmp_path / "worktrees" / "demo" / "run-1").mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1", "1")
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    saved = []
    monkeypatch.setattr(executor.jobstore, "list_jobs", lambda *a, **k: saved.copy())
    def fake_enqueue(base, tool, args, *, key, max_attempts):
        rec = {"job_id": "job-123", "status": "queued", "idem_key": key, "args": args}
        saved.append(rec)
        return rec
    monkeypatch.setattr(executor.jobstore, "enqueue", fake_enqueue)
    args = dict(project_id="demo", run_id="run-1", target="run-1",
                task="Task", thread_id="thread-123", goal_contract=approved_contract())
    first = executor.enqueue(tmp_path, **args)
    again = executor.enqueue(tmp_path, **args)
    assert first["job_id"] == again["job_id"]
    assert again["deduplicated"] is True
    changed = dict(args)
    changed["goal_contract"] = dict(approved_contract(), manifest_sha256="f" * 64)
    with pytest.raises(ValueError, match="already bound"):
        executor.enqueue(tmp_path, **changed)


def test_principal_contract_mentions_goal_without_claiming_authority():
    contract = principal.principal_contract()
    assert "goal" in contract["goal_delegation"]
    assert "not authenticated" in contract["goal_delegation"]
    assert "SELF_EVALUATED_PASS" in contract["execution_boundary"]


def test_cli_version_failure_records_failure_without_launch(tmp_path, monkeypatch):
    (tmp_path / "worktrees" / "demo" / "run-1").mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1", "1")
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    monkeypatch.setattr(executor, "ensure_account", lambda: None)
    def invalid_version(binary):
        raise RuntimeError("Claude Code /goal requires >= 2.1.139")
    monkeypatch.setattr(goal, "claude_goal_version", invalid_version)
    def must_not_launch(*args, **kwargs):
        raise AssertionError("must not launch Claude after preflight failure")
    monkeypatch.setattr(executor, "_run_claude", must_not_launch)
    outcome = executor.execute_job(
        base_dir=tmp_path, project_id="demo", run_id="run-1",
        target="run-1", task="Safe task", thread_id="thread-123",
        timeout_s=900, max_turns=5, publish=False,
        goal_contract=approved_contract())
    assert outcome["status"] == "FAILED"
    assert outcome["goal_native_invoked"] is False
    evidence_dir = tmp_path / "executor-evidence" / "demo" / "run-1"
    assert (evidence_dir / "failure.json").exists()
    assert json.loads((evidence_dir / "task.json").read_text())["goal_contract_sha256"]
