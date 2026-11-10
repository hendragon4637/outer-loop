"""Lane E Phase 0 security regressions: fail-closed execution and worktree path policy."""
import asyncio
import inspect
import os
from pathlib import Path

import pytest

from outer_loop import exec_policy as ep


@pytest.fixture
def clean_env(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)


def test_make_denied_when_sandbox_disabled(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
    for t in ("install", "test"):
        with pytest.raises(ep.ExecutionDenied, match="^SANDBOX_DISABLED"):
            ep.require_confined_make(t)


def test_make_denied_when_bwrap_missing(monkeypatch, clean_env):
    monkeypatch.setattr(ep, "_BWRAP", "/nonexistent/bwrap")
    with pytest.raises(ep.ExecutionDenied, match="^SANDBOX_UNAVAILABLE"):
        ep.require_confined_make("test")


@pytest.mark.parametrize("t", ["run", "ready", "stop", "bogus", ""])
def test_unconfinable_targets_always_denied(t, monkeypatch, clean_env):
    monkeypatch.setattr(ep, "sandbox_state", lambda: (True, "OK"))
    with pytest.raises(ep.ExecutionDenied, match="^TARGET_NOT_CONFINABLE"):
        ep.require_confined_make(t)


def test_make_allowed_only_when_sandbox_ok(monkeypatch, clean_env):
    monkeypatch.setattr(ep, "sandbox_state", lambda: (True, "OK"))
    ep.require_confined_make("install")
    ep.require_confined_make("test")


def test_disabled_flag_value_other_than_1_does_not_disable(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "0")
    monkeypatch.setattr(ep, "_BWRAP", "/nonexistent/bwrap")
    assert ep.sandbox_state() == (False, "SANDBOX_UNAVAILABLE")


@pytest.mark.parametrize("p", [
    ".git/config", ".git", "a/.git/HEAD", ".env", ".env.local", "sub/.env.production", "k/server.pem",
    "x/id_rsa", "id_ed25519.pub", ".ssh/authorized_keys", ".netrc", "creds/credentials.json",
    ".outer_loop/golden/case1.json", ".outer_loop/holdout_set/a", ".outer_loop/hidden/x", "../etc/passwd",
    "./.GIT/config", "a/../.env", "portal.env", "/.env",
])
def test_denied_paths(p):
    assert ep.is_denied(p)


@pytest.mark.parametrize("p", [
    "", ".", "src/app.py", "Makefile", ".env.example", ".outer_loop/task_spec.json",
    ".outer_loop/references/r1/files/a.png", ".outer_loop/evaluation_policy/p1/x.json", "docs/envelope.md",
    ".gitignore", ".github/workflows/ci.yml",
])
def test_allowed_paths(p):
    assert not ep.is_denied(p)


def test_symlink_alias_to_denied_file_blocked(tmp_path):
    root = tmp_path / "wt"; root.mkdir()
    (root / ".env").write_text("SECRET=1")
    (root / "innocent.txt").symlink_to(root / ".env")
    resolved = (root / "innocent.txt").resolve()
    with pytest.raises(ep.ExecutionDenied, match="resolves to a protected"):
        ep.check_read(root, "innocent.txt", resolved)


def test_symlink_outside_root_blocked(tmp_path):
    root = tmp_path / "wt"; root.mkdir()
    out = tmp_path / "secret.txt"; out.write_text("x")
    (root / "l").symlink_to(out)
    with pytest.raises(ep.ExecutionDenied, match="outside"):
        ep.check_read(root, "l", (root / "l").resolve())


def test_filter_entries_hides_protected():
    ents = [{"name": ".git"}, {"name": ".env"}, {"name": "src"}, {"name": ".env.example"}, {"name": "k.pem"}]
    assert [e["name"] for e in ep.filter_entries(ents)] == ["src", ".env.example"]


def test_mcp_tools_enforce_policy(tmp_path, monkeypatch):
    """Integration: the real MCP tool functions refuse protected paths and unconfined make."""
    import importlib
    monkeypatch.setenv("OUTER_LOOP_MCP_BASE_DIR", str(tmp_path))
    monkeypatch.setenv("OUTER_LOOP_MCP_TRANSPORT", "stdio")
    import sys
    prior = sys.modules.pop("outer_loop.mcp_server", None)  # isolate: never leak a tmp-bound module to other tests
    try:
        m = importlib.import_module("outer_loop.mcp_server")
        _run_mcp_assertions(m, tmp_path, monkeypatch)
    finally:
        sys.modules.pop("outer_loop.mcp_server", None)
        if prior is not None:
            sys.modules["outer_loop.mcp_server"] = prior


def _run_mcp_assertions(m, tmp_path, monkeypatch):

    def call(fn, *a, **k):
        r = fn(*a, **k)
        return asyncio.run(r) if inspect.isawaitable(r) else r
    root = tmp_path / "wt"; (root / ".git").mkdir(parents=True)
    (root / ".env").write_text("SECRET=1"); (root / "a.txt").write_text("ok")
    monkeypatch.setattr(m, "_resolve_target", lambda *a, **k: root.resolve())
    monkeypatch.setattr(m, "_calibration_guard", lambda *a, **k: None)
    assert call(m.read_worktree_file, "p", "workspace", "a.txt")["content"] == "ok"
    with pytest.raises(ValueError, match="PATH_DENIED"):
        call(m.read_worktree_file, "p", "workspace", ".env")
    with pytest.raises(ValueError, match="PATH_DENIED"):
        call(m.list_worktree_files, "p", "workspace", ".git")
    names = [e["name"] for e in call(m.list_worktree_files, "p", "workspace", "")["entries"]]
    assert names == ["a.txt"]
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
    monkeypatch.setattr(m.rails_mod, "run_with_deadline",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("unconfined exec reached")))
    for t in ("install", "test", "run", "ready", "stop"):
        with pytest.raises(ValueError, match="SANDBOX_DISABLED|TARGET_NOT_CONFINABLE"):
            call(m.run_make_target, "p", "workspace", t)
