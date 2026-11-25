"""Read-only Loupe TV observer tests: no Claude starts, no factory mutations."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from outer_loop import jobstore
from outer_loop import loupe_tv_supervisor_v1 as tv


def running_job(tmp_path, project="PRJ-013", run="run-5"):
    base = tmp_path / "outer-loop-home"
    base.mkdir()
    args = {"project_id": project, "run_id": run, "target": "workspace",
            "task": "SECRET PROMPT MUST NOT BE LOGGED"}
    queued = jobstore.enqueue(base, "executor_vnext_run", args)
    jobstore.claim(base, "test-worker", lease_s=300)
    run_dir = base / "executor-evidence" / project / run
    run_dir.mkdir(parents=True)
    live_file = run_dir / "claude-events.jsonl"
    live_file.write_text('{"type":"assistant","message":{"content":[]}}\n')
    live_file.chmod(0o600)
    return base, queued["job_id"], run_dir


def test_reads_running_executor_live_path_not_nested_raw(tmp_path):
    base, job_id, run_dir = running_job(tmp_path)
    (run_dir / "raw").mkdir()
    (run_dir / "raw" / "claude-events.jsonl").write_text("archived")
    original = (base / "jobs/jobs.sqlite3").stat().st_mtime_ns
    streams = tv.active_executor_runs(base)
    assert len(streams) == 1
    assert streams[0].job_id == job_id
    assert streams[0].log_dir == run_dir
    assert streams[0].log_file == run_dir / "claude-events.jsonl"
    assert (base / "jobs/jobs.sqlite3").stat().st_mtime_ns == original


def test_observer_excludes_queued_done_and_expired_leases(tmp_path):
    base, job_id, run_dir = running_job(tmp_path)
    assert len(tv.active_executor_runs(base, now=10**12)) == 0
    assert jobstore.finish(base, job_id, "test-worker", 1, status="done",
                           result={"status": "COMPLETE"})
    assert tv.active_executor_runs(base) == []


def test_missing_log_or_empty_log_does_not_open_window(tmp_path):
    base, _, run_dir = running_job(tmp_path)
    logfile = run_dir / "claude-events.jsonl"
    logfile.write_bytes(b"")
    assert tv.active_executor_runs(base) == []
    logfile.unlink()
    assert tv.active_executor_runs(base) == []


def test_rejects_symlink_and_out_of_scope_log(tmp_path):
    base, _, run_dir = running_job(tmp_path)
    live_file = run_dir / "claude-events.jsonl"
    live_file.unlink()
    victim = tmp_path / "outside.jsonl"
    victim.write_text('{"type":"assistant"}\n')
    live_file.symlink_to(victim)
    assert tv.active_executor_runs(base) == []


def test_non_executor_job_is_not_monitored(tmp_path):
    base = tmp_path / "home"
    base.mkdir()
    jobstore.enqueue(base, "raib_vnext_preprocess", {
        "project_id": "PRJ-013", "run_id": "run-1"})
    assert tv.active_executor_runs(base) == []


def test_launch_targets_only_xterm_loupe_and_exact_run_directory(tmp_path):
    base, _, run_dir = running_job(tmp_path)
    run = tv.active_executor_runs(base)[0]
    xterm, loupe = tmp_path / "xterm", tmp_path / "loupe"
    xterm.write_text("#!/bin/sh\n"); loupe.write_text("#!/bin/sh\n")
    xterm.chmod(0o755); loupe.chmod(0o755)
    cmd = tv.launch_argv(xterm, loupe, run, display_slot=2)
    assert cmd[:3] == [str(xterm), "-T", "Factory Executor PRJ-013 / run-5"]
    assert cmd[-3:] == ["-e", str(loupe), str(run_dir)]
    assert "claude" not in cmd
    assert "SECRET" not in repr(cmd)


@pytest.mark.parametrize("display", [":98", ":99", "", "localhost:0",
                                      "tcp://host:0", ":0;sh -c whoami"])
def test_rejects_unsafe_or_agent_virtual_display(display):
    with pytest.raises(ValueError):
        tv._child_env(display)


def test_supervisor_launches_stops_only_own_window_and_not_claude(tmp_path, monkeypatch):
    base, job_id, run_dir = running_job(tmp_path)
    run = tv.active_executor_runs(base)[0]
    t, l = tmp_path / "xterm", tmp_path / "loupe"
    t.write_text("x"); l.write_text("x"); t.chmod(0o755); l.chmod(0o755)
    created = []
    signaled = []

    class FakeProc:
        pid = 20042
        def __init__(self, argv, **kw):
            created.append((argv, kw))
            self.done = False
        def poll(self):
            return 0 if self.done else None
        def wait(self, timeout=0):
            self.done = True
            return 0

    def fake_kill(pid, sig):
        signaled.append((pid, sig))
        assert pid == 20042

    monkeypatch.setattr(tv.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(tv.os, "killpg", fake_kill)

    sup = tv.TVSupervisor(base, t, l, ":0", close_after_seconds=5)
    assert sup.tick(now=10) == ["VIEWER_STARTED:" + job_id]
    assert len(created) == 1
    assert created[0][0][-2:] == [str(l), str(run_dir)]
    assert created[0][1]["stdin"] == tv.subprocess.DEVNULL
    assert sup.tick(now=11) == []
    assert len(created) == 1
    # Real factory ledger marks job complete, monitor only follows it.
    assert jobstore.finish(base, job_id, "test-worker", 1, status="done")
    assert sup.tick(now=12) == []
    assert sup.tick(now=18) == ["VIEWER_CLOSED:" + job_id]
    assert signaled and signaled[0][0] == 20042
    assert jobstore.get(base, job_id)["status"] == "done"


def test_user_closed_terminal_does_not_restart_repeatedly(tmp_path, monkeypatch):
    base, job_id, _ = running_job(tmp_path)
    terminal, loupe = tmp_path / "xterm", tmp_path / "loupe"
    terminal.write_text("x"); loupe.write_text("x")
    terminal.chmod(0o755); loupe.chmod(0o755)
    calls = []

    class FakeProc:
        pid = 20043
        def __init__(self, *args, **kwargs):
            self.done = False
            calls.append(self)
        def poll(self):
            return 0 if self.done else None

    monkeypatch.setattr(tv.subprocess, "Popen", FakeProc)
    sup = tv.TVSupervisor(base, terminal, loupe, ":0")
    sup.tick(now=1)
    assert len(calls) == 1
    calls[0].done = True
    assert sup.tick(now=2) == ["VIEWER_EXITED:" + job_id]
    assert sup.tick(now=3) == []
    assert len(calls) == 1


def test_unit_is_disabled_by_default_and_does_not_override_worker():
    unit = Path("deploy/loupe/outer-loop-loupe-tv.service").read_text()
    assert "ExecStart=" in unit
    assert "loupe_tv_supervisor_v1" in unit
    assert "OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS" not in unit
    assert "OUTER_LOOP_EXECUTOR_BROWSER" not in unit
    assert "OUTER_LOOP_LOUPE_TV_LIVE_FLUSH" not in unit
    assert "Wants=outer-loop-worker" not in unit
