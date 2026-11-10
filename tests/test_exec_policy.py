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


def test_mcp_run_make_target_refuses_unconfined(tmp_path, monkeypatch):
    """Integration: the real MCP tool never reaches an unconfined executor."""
    import importlib, sys
    monkeypatch.setenv("OUTER_LOOP_MCP_BASE_DIR", str(tmp_path))
    monkeypatch.setenv("OUTER_LOOP_MCP_TRANSPORT", "stdio")
    prior = sys.modules.pop("outer_loop.mcp_server", None)
    try:
        m = importlib.import_module("outer_loop.mcp_server")
        monkeypatch.setattr(m, "_resolve_target", lambda *a, **k: tmp_path)
        monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
        monkeypatch.setattr(m.rails_mod, "run_with_deadline",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("unconfined exec reached")))
        for t in ("install", "test", "run", "ready", "stop"):
            with pytest.raises(ValueError, match="SANDBOX_DISABLED|TARGET_NOT_CONFINABLE"):
                r = m.run_make_target("p", "workspace", t)
                asyncio.run(r) if inspect.isawaitable(r) else r
    finally:
        sys.modules.pop("outer_loop.mcp_server", None)
        if prior is not None:
            sys.modules["outer_loop.mcp_server"] = prior
