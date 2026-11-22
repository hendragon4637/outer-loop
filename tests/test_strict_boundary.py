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
    # A worktree may legitimately be under /home. Only its single
    # resolved path may be bound; never expose the parent home directory.
    mounts = [(command[i + 1], command[i + 2])
              for i, arg in enumerate(command[:-2]) if arg in ("--bind", "--ro-bind")]
    writable = [pair for i, pair in enumerate(mounts) if pair[0] == str(tmp_path.resolve())]
    assert writable == [(str(tmp_path.resolve()), str(tmp_path.resolve()))]
    assert ("/home", "/home") not in mounts
    assert ("/home/aipc", "/home/aipc") not in mounts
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
    for tool in ("run_start", "run_resume", "run_make_target", "promote_candidate", "list_fies_events", "capability_execute"):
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


def test_strict_make_target_uses_sandbox_not_host_shell(monkeypatch, tmp_path):
    monkeypatch.setenv("OUTER_LOOP_MCP_BASE_DIR", str(tmp_path))
    monkeypatch.setenv("OUTER_LOOP_MCP_TRANSPORT", "stdio")
    monkeypatch.delenv("OUTER_LOOP_MCP_TOKEN", raising=False)
    from outer_loop import mcp_server
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    called = []

    def isolated(argv, *, cwd, timeout):
        called.append((argv, cwd, timeout))
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    monkeypatch.setattr(mcp_server, "_resolve_target", lambda *a, **kw: tmp_path)
    monkeypatch.setattr(mcp_server.git_ops, "load_project_env", lambda *a: {})
    monkeypatch.setattr(mcp_server.sandbox, "strict_artifact_run", isolated)
    monkeypatch.setattr(mcp_server.rails_mod, "run_with_deadline",
                        lambda *a, **kw: pytest.fail("host shell path must not run"))
    for target in ("install", "test"):
        result = mcp_server.run_make_target.__wrapped__(
            project_id="fake", kind="run_worktree", target=target, run_number=1
        )
        assert result["exit_code"] == 0
    assert [a[0] for a in called] == [["make", "install"], ["make", "test"]]


def test_strict_sandbox_never_inherits_credentials(monkeypatch, tmp_path):
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda self: True if str(self) == "/usr/bin/bwrap" else original_is_file(self))
    monkeypatch.setattr(os, "access", lambda path, mode: True if path == "/usr/bin/bwrap" else False)
    monkeypatch.setenv("OUTER_LOOP_GITHUB_TOKEN", "dont-leak")
    seen = []

    def fake_group(argv, *, cwd, env, **kwargs):
        seen.append((argv, env))
        return subprocess.CompletedProcess(argv, 0, "ok", "")

    monkeypatch.setattr(sandbox, "_run_group", fake_group)
    sandbox.strict_artifact_run(["make", "test"], cwd=tmp_path, timeout=3)
    assert len(seen) == 1
    assert "OUTER_LOOP_GITHUB_TOKEN" not in seen[0][1]
    assert "dont-leak" not in repr(seen[0][0])


def test_strict_makefile_precondition_fails_closed_without_sandbox(monkeypatch, tmp_path):
    from outer_loop import git_ops
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
    marker = tmp_path.parent / "must-not-be-written-marker"
    (tmp_path / "Makefile").write_text(
        f"install:\n\t@touch {marker}\n"
        f"test:\n\t@true\n"
    )
    ok, reason = git_ops.run_makefile_install(tmp_path)
    assert not ok
    assert "STRICT_SANDBOX_DISABLED" in reason
    assert not marker.exists()


def test_strict_requires_make_test_even_when_optional_flag_unset(monkeypatch, tmp_path):
    from outer_loop import nodes, git_ops
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.delenv("OUTER_LOOP_VERIFY_MAKE_TEST", raising=False)
    monkeypatch.setattr(git_ops, "verify_outer_loop_untampered", lambda *a, **k: None)
    monkeypatch.setattr(git_ops, "write_and_commit_outer_loop_files", lambda *a, **kw: "a" * 40)
    monkeypatch.setattr(git_ops, "check_makefile_precondition", lambda *a: (True, "ok"))
    monkeypatch.setattr(git_ops, "run_makefile_install", lambda *a, **kw: (True, "ok"))
    monkeypatch.setattr(git_ops, "load_project_env", lambda *a: {})
    monkeypatch.setattr(git_ops, "run_makefile_test", lambda *a, **kw: (False, "test failed"))
    res = nodes.check_precondition(
        {"worktree_path": str(tmp_path), "outer_loop_commit_sha": "a" * 40,
         "submission": {}, "project_id": "demo"},
        {"configurable": {"base_dir": str(tmp_path)}},
    )
    assert res["precondition_status"] == "failed"
    assert res["precondition_fail_reason"] == "test failed"
