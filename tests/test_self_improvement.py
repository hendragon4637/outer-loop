import importlib.util
import subprocess
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "outer_loop" / "intelligence" / "self_improvement.py"
spec = importlib.util.spec_from_file_location("si_under_test", MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SelfImprovementManager = module.SelfImprovementManager


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def init_repo(repo):
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("baseline\n")
    git(repo, "add", "README.md")
    git(repo, "commit", "-qm", "baseline")


def test_create_isolated_worktree_and_reproducible_baseline(tmp_path):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = SelfImprovementManager(tmp_path / "factory")
    mission = manager.create(repo, "Improve docs", "Clarify the quickstart")
    assert Path(mission["worktree"]).is_dir()
    assert mission["authority"]["may_merge"] is False
    assert manager.inspect(mission["mission_id"])["working_tree_clean"] is True


def test_proposal_flags_protected_control_changes(tmp_path):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = SelfImprovementManager(tmp_path / "factory")
    mission = manager.create(repo, "Change rails", "Attempt a protected change")
    wt = Path(mission["worktree"])
    (wt / "outer_loop").mkdir()
    (wt / "outer_loop" / "rails.py").write_text("# changed\n")
    proposal = manager.proposal(mission["mission_id"])
    assert proposal["review_status"] == "blocked_protected_changes"
    assert "outer_loop/rails.py" in proposal["protected_file_changes"]


def test_check_allowlist_rejects_arbitrary_commands(tmp_path):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = SelfImprovementManager(tmp_path / "factory")
    mission = manager.create(repo, "Test", "Run checks")
    import pytest
    with pytest.raises(ValueError, match="unsupported check"):
        manager.run_check(mission["mission_id"], "bash -c rm")


def test_check_uses_verified_current_interpreter():
    argv = module._check_argv("pytest")
    assert Path(argv[0]).is_absolute()
    assert Path(argv[0]) == Path(module.sys.executable)
    assert Path(argv[0]).resolve() == Path(module.sys.executable).resolve()
    assert argv[1:] == ("-m", "pytest")
    assert not any(name in " ".join(argv).lower() for name in ("opencode", "promptfoo"))


def test_check_rejects_missing_interpreter(monkeypatch, tmp_path):
    monkeypatch.setattr(module.sys, "executable", str(tmp_path / "missing-python"))
    import pytest
    with pytest.raises(RuntimeError, match="unavailable"):
        module._check_argv("compileall")


def test_check_rejects_non_python_executable(monkeypatch):
    monkeypatch.setattr(module.sys, "executable", "/bin/sh")
    import pytest
    with pytest.raises(RuntimeError, match="Python binary"):
        module._check_argv("pytest")


def test_check_keeps_sanitized_environment(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(
        module.subprocess,
        "run",
        lambda *a, **kw: captured.update(kw) or subprocess.CompletedProcess(a[0], 0, "", ""),
    )
    module._run(("/usr/bin/true",), cwd=tmp_path)
    assert captured["shell"] is False
    assert captured["env"] == {
        "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
    }


def test_check_tool_dir_exposes_only_verified_dependencies(monkeypatch, tmp_path):
    repomix = tmp_path / "repomix"
    node = tmp_path / "node"
    repomix.write_text("#!/bin/sh\nexit 0\n")
    node.write_text("#!/bin/sh\nexit 0\n")
    repomix.chmod(0o700)
    node.chmod(0o700)
    monkeypatch.setattr(module, "_approved_node_tool_dir", lambda: tmp_path)
    with module._check_tool_dir() as value:
        entries = sorted(Path(value).iterdir())
        assert [entry.name for entry in entries] == ["node", "repomix"]
        assert all(entry.is_symlink() for entry in entries)
        assert not any(entry.name in {"opencode", "promptfoo", "npm", "npx"} for entry in entries)
    assert not Path(value).exists()


def test_check_tool_dir_fails_closed_when_dependency_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(module, "_approved_node_tool_dir", lambda: tmp_path)
    import pytest
    with pytest.raises(RuntimeError, match="unavailable"):
        module._check_tool_dir()


def test_unapproved_path_shadowing_rejected(monkeypatch, tmp_path):
    import pytest
    shadow = tmp_path / "shadow"
    shadow.mkdir()
    (shadow / "node").write_text("#!/bin/sh\nexit 0\n")
    (shadow / "node").chmod(0o700)
    monkeypatch.delenv("OUTER_LOOP_SI_NODE_BIN_DIR", raising=False)
    monkeypatch.setattr(module.shutil, "which", lambda _: str(shadow / "node"))
    with pytest.raises(RuntimeError, match="approved versioned NVM"):
        module._approved_node_tool_dir()


def test_approved_versioned_nvm_node_dir(monkeypatch, tmp_path):
    import pytest
    version_bin = tmp_path / ".nvm" / "versions" / "node" / "v22.2.0" / "bin"
    version_bin.mkdir(parents=True)
    version_bin.chmod(0o700)
    node = version_bin / "node"
    node.write_text("node executable")
    node.chmod(0o700)
    monkeypatch.delenv("OUTER_LOOP_SI_NODE_BIN_DIR", raising=False)
    monkeypatch.setattr(module.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(module.shutil, "which", lambda _: str(node))
    assert module._approved_node_tool_dir() == version_bin


def test_untrusted_tool_directory_mode_rejected(monkeypatch, tmp_path):
    import pytest
    tool_dir = tmp_path / "nvm-bin"
    tool_dir.mkdir()
    tool_dir.chmod(0o777)
    monkeypatch.setenv("OUTER_LOOP_SI_NODE_BIN_DIR", str(tool_dir))
    with pytest.raises(RuntimeError, match="ownership/mode"):
        module._approved_node_tool_dir()


def test_approved_tools_reject_writable_binary(monkeypatch, tmp_path):
    import pytest
    tool_dir = tmp_path / "bin"
    tool_dir.mkdir(mode=0o700)
    node = tool_dir / "node"
    node.write_text("#!/bin/sh\nexit 0\n")
    node.chmod(0o777)
    with pytest.raises(RuntimeError, match="unsafe"):
        module._verified_tool("node", tool_dir)


def test_explicit_approved_tool_dir_has_no_path_search(monkeypatch, tmp_path):
    tool_dir = tmp_path / "bin"
    tool_dir.mkdir(mode=0o700)
    for name in ("node", "repomix"):
        path = tool_dir / name
        path.write_text("#!/bin/sh\nexit 0\n")
        path.chmod(0o700)
    monkeypatch.setenv("OUTER_LOOP_SI_NODE_BIN_DIR", str(tool_dir))
    monkeypatch.setattr(module.shutil, "which", lambda _: "/tmp/untrusted/node")
    assert module._approved_node_tool_dir() == tool_dir
    with module._check_tool_dir() as location:
        assert sorted(p.name for p in Path(location).iterdir()) == ["node", "repomix"]


def test_mission_id_cannot_escape(tmp_path):
    manager = SelfImprovementManager(tmp_path / "factory")
    import pytest
    with pytest.raises(ValueError, match="mission id"):
        manager.inspect("../escape")


def test_proposal_includes_untracked_text_file_contents(tmp_path):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = SelfImprovementManager(tmp_path / "factory")
    mission = manager.create(repo, "Add guide", "Add a new guide")
    wt = Path(mission["worktree"])
    (wt / "GUIDE.md").write_text("new guide content\n")
    proposal = manager.proposal(mission["mission_id"])
    saved = Path(proposal["proposal_file"]).read_text()
    assert "new guide content" in saved
    assert "GUIDE.md" in proposal["changed_files"]


def test_proposal_without_successful_checks_is_blocked(tmp_path):
    repo = tmp_path / "repo"
    init_repo(repo)
    manager = SelfImprovementManager(tmp_path / "factory")
    mission = manager.create(repo, "Docs", "Improve docs")
    wt = Path(mission["worktree"])
    (wt / "README.md").write_text("updated docs\n")
    proposal = manager.proposal(mission["mission_id"])
    assert proposal["review_status"] == "blocked_checks"
    assert proposal["all_recorded_checks_passed"] is False
