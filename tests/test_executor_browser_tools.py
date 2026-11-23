"""Opt-in headless browser tooling: scoped MCP, Chromium cache and sandbox guard."""
import json
from pathlib import Path

import pytest

from outer_loop import executor_vnext as ex
from outer_loop import executor_sandbox_v1 as sb


def test_browser_default_disabled(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_BROWSER", raising=False)
    assert ex.browser_tools_enabled() is False


def test_browser_requires_sandbox(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_BROWSER", "1")
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_SANDBOX", raising=False)
    with pytest.raises(ValueError, match="requires enabled"):
        ex.browser_tools_enabled()
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_SANDBOX", "1")
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
    with pytest.raises(ValueError, match="requires enabled"):
        ex.browser_tools_enabled()
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    assert ex.browser_tools_enabled() is True


def test_browser_config_exposes_only_playwright(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_CHROMIUM_NO_SANDBOX", raising=False)
    cfg = ex.browser_mcp_config()
    assert list(cfg["mcpServers"]) == ["playwright"]
    assert cfg["mcpServers"]["playwright"]["command"] == "playwright-mcp"
    assert cfg["mcpServers"]["playwright"]["args"] == [
        "--isolated", "--headless", "--browser", "chromium"]
    assert "ssh" not in json.dumps(cfg) and "token" not in json.dumps(cfg).lower()
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_CHROMIUM_NO_SANDBOX", "1")
    assert ex.browser_mcp_config()["mcpServers"]["playwright"]["args"][-1] == "--no-sandbox"
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_CHROMIUM_NO_SANDBOX", "bad")
    with pytest.raises(ValueError, match="invalid"):
        ex.browser_mcp_config()


def test_invalid_browser_flag_fails_closed(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_BROWSER", "true")
    with pytest.raises(ValueError, match="invalid"):
        ex.browser_tools_enabled()


def test_browser_cache_mount_without_mcp_leak(tmp_path, monkeypatch):
    import subprocess
    home = tmp_path / "home"
    cache = home / ".cache" / "ms-playwright"
    cache.mkdir(parents=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a").write_text("hello")
    creds = tmp_path / "cred"
    creds.write_text("{}")
    cmd = sb.build(["/bin/true"], worktree=repo, home=home, credentials=creds,
                   browser_cache=cache)
    mounts = [(cmd[i + 1], cmd[i + 2]) for i, arg in enumerate(cmd[:-2]) if arg == "--ro-bind"]
    assert (str(cache), str(cache)) in mounts
    assert "--bind" not in cmd[cmd.index(str(cache)) - 1:cmd.index(str(cache)) + 1]
    assert "PLAYWRIGHT_BROWSERS_PATH" in cmd
    assert str(home / ".claude.json") not in cmd
    with pytest.raises(sb.SandboxError, match="browser cache"):
        sb.build(["/bin/true"], worktree=repo, home=home, credentials=creds,
                 browser_cache=home / ".ssh")
