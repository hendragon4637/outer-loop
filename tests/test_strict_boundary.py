"""Strict host boundary and role authorization regression tests."""
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from outer_loop import sandbox, mcp_roles
from outer_loop.runtime_guardrails import RuntimeGuardViolation


def test_strict_make_never_executes_when_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
    with pytest.raises(RuntimeGuardViolation, match="STRICT_SANDBOX_DISABLED"):
        sandbox.strict_artifact_run(["make", "install"], cwd=tmp_path, timeout=2)


def test_strict_make_requires_trusted_bwrap_binary(tmp_path, monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    monkeypatch.setattr(Path, "is_file", lambda self: False if str(self) == "/usr/bin/bwrap" else True)
    with pytest.raises(RuntimeGuardViolation, match="STRICT_SANDBOX_UNAVAILABLE"):
        sandbox.strict_artifact_run(["make", "install"], cwd=tmp_path, timeout=2)


def test_strict_sandbox_does_not_use_parent_secrets(monkeypatch, tmp_path):
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "/usr/bin/bwrap" else original_is_file(self))
    monkeypatch.setattr(os, "access", lambda path, mode: True if path == "/usr/bin/bwrap" else False)
    command = sandbox._strict_bwrap_command(tmp_path, ["make", "test"])
    assert command[0] == "/usr/bin/bwrap"
    assert "--unshare-net" in command
    assert "--clearenv" in command
    assert "--bind" in command
    assert "--ro-bind" in command
    assert "/home" not in command
    assert "OUTER_LOOP_GITHUB_TOKEN" not in " ".join(command)


def test_role_auth_denies_missing_or_wrong_credential(monkeypatch):
    from mcp.server.auth.middleware import auth_context
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(auth_context, "get_access_token", lambda: None)
    with pytest.raises(RuntimeGuardViolation, match="STRICT_AUTH_REQUIRED"):
        mcp_roles.require_role("factory-reviewer")
    monkeypatch.setattr(auth_context, "get_access_token", lambda: SimpleNamespace(client_id="builder", scopes=["outer-loop", "factory-builder"]))
    with pytest.raises(RuntimeGuardViolation, match="STRICT_ROLE_REQUIRED"):
        mcp_roles.require_role("factory-reviewer")
    monkeypatch.setattr(auth_context, "get_access_token", lambda: SimpleNamespace(client_id="reviewer", scopes=["outer-loop", "factory-reviewer"]))
    assert mcp_roles.require_role("factory-reviewer") == "reviewer"
    with pytest.raises(RuntimeGuardViolation, match="Reviewer actor must match"):
        mcp_roles.verify_review_actor({"reviewer_actor": "forged"}, "reviewer")


def test_auth_scopes_are_not_enforced_by_stdio_in_observe(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    assert mcp_roles.require_role("factory-reviewer") is None


def test_reviewer_token_is_least_privileged_across_all_mcp_tools(monkeypatch):
    from mcp.server.auth.middleware import auth_context
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(auth_context, "get_access_token",
                        lambda: SimpleNamespace(client_id="reviewer", scopes=["outer-loop", "factory-reviewer"]))
    mcp_roles.authorize_tool("run_submit_external_review")
    mcp_roles.authorize_tool("northstar_audit_status")
    for tool in ("run_start", "run_resume", "run_make_target", "promote_candidate", "list_fies_events"):
        with pytest.raises(RuntimeGuardViolation, match="REVIEWER_SCOPE_DENIED"):
            mcp_roles.authorize_tool(tool)
    monkeypatch.setattr(auth_context, "get_access_token",
                        lambda: SimpleNamespace(client_id="builder", scopes=["outer-loop", "factory-builder"]))
    with pytest.raises(RuntimeGuardViolation, match="BUILDER_SCOPE_DENIED"):
        mcp_roles.authorize_tool("run_submit_external_review")


def test_stdio_cannot_mutate_protected_review_state(monkeypatch):
    from mcp.server.auth.middleware import auth_context
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(auth_context, "get_access_token", lambda: None)
    with pytest.raises(RuntimeGuardViolation, match="STRICT_AUTH_REQUIRED"):
        mcp_roles.authorize_tool("run_submit_external_review")
    mcp_roles.authorize_tool("run_status")
