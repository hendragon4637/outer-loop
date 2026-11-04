import json

import pytest

from outer_loop import shell_mcp


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_MCP_BASE_DIR", str(tmp_path))
    monkeypatch.delenv("OUTER_LOOP_SHELL_MCP", raising=False)
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    return tmp_path


def _rows(base):
    return [json.loads(x) for x in (base / ".rails" / "shell_actions.jsonl").read_text().splitlines()]


def test_runs_and_logs(base):
    r = shell_mcp.run("echo hi; echo err >&2; exit 3")
    assert r["returncode"] == 3 and "hi" in r["output"] and "err" in r["output"]
    assert _rows(base)[-1]["returncode"] == 3 and _rows(base)[-1]["as_root"] is False


def test_timeout(base):
    assert shell_mcp.run("sleep 5", timeout=1)["returncode"] == 124


def test_root_needs_confirmed_named_person_and_is_logged(base):
    with pytest.raises(ValueError, match="NEEDS_HUMAN_CONFIRMATION"):
        shell_mcp.run("id", as_root=True)
    with pytest.raises(ValueError, match="NEEDS_HUMAN_NAME"):
        shell_mcp.run("id", as_root=True, human_confirmed=True, approved_by="claude")
    assert "NEEDS_HUMAN" in (base / ".rails" / "human_actions.jsonl").read_text()
    assert not (base / ".rails" / "shell_actions.jsonl").exists()


def test_off_switch(base, monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_SHELL_MCP", "0")
    with pytest.raises(ValueError, match="SHELL_MCP_OFF"):
        shell_mcp.run("true")


def test_output_is_capped(base):
    r = shell_mcp.run("head -c 50000 /dev/zero | tr '\\0' x")
    assert r["truncated"] and len(r["output"]) == shell_mcp.MAX_OUT


def test_strict_mode_rejects_all_unrestricted_shell_commands(base, monkeypatch):
    from outer_loop.runtime_guardrails import RuntimeGuardViolation
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    with pytest.raises(RuntimeGuardViolation, match="unrestricted AI-device shell"):
        shell_mcp.run("env bash -c 'opencode run'")
    with pytest.raises(RuntimeGuardViolation):
        shell_mcp.run("id", as_root=True, human_confirmed=True, approved_by="human")
    assert not (base / ".rails" / "shell_actions.jsonl").exists()
