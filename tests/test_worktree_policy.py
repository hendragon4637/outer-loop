"""Lane E Phase 0a: worktree read/list policy regressions."""
import asyncio
import inspect
import os
from pathlib import Path

import pytest

from outer_loop import worktree_policy as wp


@pytest.mark.parametrize("p", [
    ".git/config", ".git", "a/.git/HEAD", ".env", ".env.local", "sub/.env.production", "k/server.pem",
    "x/id_rsa", "id_ed25519.pub", ".ssh/authorized_keys", ".netrc", "creds/credentials.json",
    ".outer_loop/golden/case1.json", ".outer_loop/holdout_set/a", ".outer_loop/hidden/x", "../etc/passwd",
    "./.GIT/config", "a/../.env", "portal.env", "/.env",
    ".env~", "app.env", "x.env", "deploy_key", ".config/gh/hosts.yml", ".docker/config.json",
    "service-account-prod.json", "secrets.yaml",
])
def test_denied_paths(p):
    assert wp.is_denied(p)


@pytest.mark.parametrize("p", [
    "", ".", "src/app.py", "Makefile", ".env.example", ".outer_loop/task_spec.json",
    ".outer_loop/references/r1/files/a.png", ".outer_loop/evaluation_policy/p1/x.json", "docs/envelope.md",
    ".gitignore", ".github/workflows/ci.yml", "src/credentials_form.py", "tests/test_env.py", "src/token_bucket.py",
])
def test_allowed_paths(p):
    assert not wp.is_denied(p)


def test_symlink_alias_to_denied_file_blocked(tmp_path):
    root = tmp_path / "wt"; root.mkdir()
    (root / ".env").write_text("SECRET=1")
    (root / "innocent.txt").symlink_to(root / ".env")
    resolved = (root / "innocent.txt").resolve()
    with pytest.raises(wp.PathDenied, match="resolves to a protected"):
        wp.check_read(root, "innocent.txt", resolved)


def test_symlink_outside_root_blocked(tmp_path):
    root = tmp_path / "wt"; root.mkdir()
    out = tmp_path / "secret.txt"; out.write_text("x")
    (root / "l").symlink_to(out)
    with pytest.raises(wp.PathDenied, match="outside"):
        wp.check_read(root, "l", (root / "l").resolve())


def test_filter_entries_hides_protected():
    ents = [{"name": ".git"}, {"name": ".env"}, {"name": "src"}, {"name": ".env.example"}, {"name": "k.pem"}]
    assert [e["name"] for e in wp.filter_entries(ents)] == ["src", ".env.example"]


def test_hardlink_alias_to_denied_file_blocked(tmp_path):
    root = tmp_path / "wt"; root.mkdir()
    (root / ".env").write_text("S=1")
    os.link(root / ".env", root / "harmless.txt")
    with pytest.raises(wp.PathDenied, match="hard-linked"):
        wp.check_read(root, "harmless.txt", (root / "harmless.txt").resolve())


def test_known_residual_gaps_are_documented_not_hidden():
    # a denylist cannot know every secret name; these are NOT blocked and need the Phase 1 allowlist
    assert not wp.is_denied("token.txt")
    assert not wp.is_denied(".outer_loop/rubric_private.json")


def test_mcp_read_tools_enforce_policy(tmp_path, monkeypatch):
    import importlib, sys
    monkeypatch.setenv("OUTER_LOOP_MCP_BASE_DIR", str(tmp_path))
    monkeypatch.setenv("OUTER_LOOP_MCP_TRANSPORT", "stdio")
    prior = sys.modules.pop("outer_loop.mcp_server", None)
    try:
        m = importlib.import_module("outer_loop.mcp_server")
        call = lambda fn, *a, **k: (lambda r: asyncio.run(r) if inspect.isawaitable(r) else r)(fn(*a, **k))
        root = tmp_path / "wt"; (root / ".git").mkdir(parents=True)
        (root / ".env").write_text("SECRET=1"); (root / "a.txt").write_text("ok")
        monkeypatch.setattr(m, "_resolve_target", lambda *a, **k: root.resolve())
        monkeypatch.setattr(m, "_calibration_guard", lambda *a, **k: None)
        assert call(m.read_worktree_file, "p", "workspace", "a.txt")["content"] == "ok"
        with pytest.raises(ValueError, match="PATH_DENIED"):
            call(m.read_worktree_file, "p", "workspace", ".env")
        with pytest.raises(ValueError, match="PATH_DENIED"):
            call(m.list_worktree_files, "p", "workspace", ".git")
        assert [e["name"] for e in call(m.list_worktree_files, "p", "workspace", "")["entries"]] == ["a.txt"]
    finally:
        sys.modules.pop("outer_loop.mcp_server", None)
        if prior is not None:
            sys.modules["outer_loop.mcp_server"] = prior
