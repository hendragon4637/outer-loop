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
