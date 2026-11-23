"""Opt-in headless Claude permission bypass must never disable host isolation.

These tests do not spawn Claude and do not require credentials.
"""
import pytest

from outer_loop import executor_vnext as ex


def test_default_remains_accept_edits(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS", raising=False)
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_PERMISSION", raising=False)
    assert ex.executor_permission_flags() == ["--permission-mode", "acceptEdits"]


@pytest.mark.parametrize("mode", ["default", "plan", "acceptEdits"])
def test_existing_permission_modes_still_supported(monkeypatch, mode):
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS", "0")
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_PERMISSION", mode)
    assert ex.executor_permission_flags() == ["--permission-mode", mode]


def test_opt_in_emits_exact_cli_flag_with_sandbox(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS", "1")
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_SANDBOX", "1")
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    assert ex.executor_permission_flags() == ["--dangerously-skip-permissions"]


@pytest.mark.parametrize("sandbox,disabled", [("0", "0"), ("", "0"), ("1", "1")])
def test_opt_in_requires_enforced_sandbox(monkeypatch, sandbox, disabled):
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS", "1")
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_SANDBOX", sandbox)
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", disabled)
    with pytest.raises(ValueError, match="requires enabled executor Bubblewrap sandbox"):
        ex.executor_permission_flags()


def test_invalid_bypass_setting_fails_closed(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS", "true")
    with pytest.raises(ValueError, match="invalid OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS"):
        ex.executor_permission_flags()


def test_unsupported_legacy_mode_still_rejected(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS", raising=False)
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_PERMISSION", "bypassPermissions")
    with pytest.raises(ValueError, match="unsupported Claude permission mode"):
        ex.executor_permission_flags()
