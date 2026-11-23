"""Offline contract regressions for canonical Principal dispatch. No Claude or live state."""
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from outer_loop import principal_approved_dispatch_v1 as dispatch
from outer_loop import autonomy_policy_v1 as policy


H = "a" * 64


def request():
    return {
        "schema_version": dispatch.SCHEMA,
        "project_id": "project-a", "run_id": "run-1",
        "thread_id": "msg_thread123", "task": "Implement and test",
        "timeout_s": 3600, "max_turns": 48, "playbooks": [],
        "goal_contract": {
            "schema_version": "executor-goal-contract.v1",
            "north_star_ref": "north-star-1", "north_star_sha256": H,
            "task_spec_ref": "task-spec-1", "task_spec_sha256": H,
            "manifest_version": "manifest-v1", "manifest_sha256": H,
            "approval_ref": "policy:owner-policy-1",
            "thread_id": "msg_thread123", "run_id": "run-1",
            "acceptance_criteria": ["Acceptance A"],
            "evidence_requirements": ["Real make test evidence"],
        },
    }


def setup_good(tmp_path, monkeypatch):
    base = tmp_path
    wt = base / "worktrees" / "project-a" / "run-1"
    wt.mkdir(parents=True)
    frozen = wt / "tests" / "frozen.py"
    frozen.parent.mkdir()
    frozen.write_text("pass\n")
    pol = {"policy_id": "owner-policy-1", "tier": "protected",
           "manifest_sha256": H, "budget": {"max_runs": 2, "max_repair_attempts": 2},
           "frozen_files": {"tests/frozen.py": hashlib.sha256(frozen.read_bytes()).hexdigest()}}
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1", "1")
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT", "1")
    monkeypatch.setattr(dispatch.executor, "ensure_account", lambda: None)
    monkeypatch.setattr(dispatch.executor, "isolation_enabled", lambda: True)
    monkeypatch.setattr(dispatch.executor, "resolve_worktree", lambda *args: wt)
    monkeypatch.setattr(dispatch.rails, "is_paused", lambda *args: False)
    monkeypatch.setattr(dispatch.infra, "inspect", lambda **kw: {"status": "PASS", "errors": []})
    monkeypatch.setattr(dispatch.store, "for_project", lambda *args: ({"policy": pol}, pol))
    monkeypatch.setattr(dispatch.policy, "validate_shape", lambda *args: None)
    monkeypatch.setattr(dispatch.policy, "canonical", lambda data: b"policy-bytes")
    state = {"project_id": "project-a", "run_number": 1,
             "worktree_path": str(wt), "run_branch": "project-a/run-1",
             "task_spec": {"acceptance_criteria": [{"id": "a", "statement": "A"}]}}
    graph = SimpleNamespace(get_state=lambda config: SimpleNamespace(
        next=("await_inner_loop",), values=state))
    monkeypatch.setattr(dispatch.lifecycle, "_factory_run", lambda *args: (graph, {}, 1))
    from outer_loop import autonomy_controller_v1 as controller
    monkeypatch.setattr(controller, "manifest_sha256", lambda *args: H)
    monkeypatch.setattr(dispatch, "_git", lambda wt, *args: (
        "project-a/run-1" if args == ("branch", "--show-current") else ""))
    return base, wt, pol


def test_read_only_check_never_enqueues(tmp_path, monkeypatch):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    monkeypatch.setattr(dispatch.executor, "enqueue", lambda *a, **k: pytest.fail("queued on check"))
    got = dispatch.dispatch(base, request(), dry_run=True)
    assert got["status"] == "PASS"
    assert got["shell_actor_authenticated"] is False
    assert got["independent_review_proven"] is False


def test_single_canonical_enqueue_with_run_binding(tmp_path, monkeypatch):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    seen = []
    def enqueue(*args, **kw):
        seen.append(kw)
        return {"job_id": "job123", "status": "queued"}
    monkeypatch.setattr(dispatch.executor, "enqueue", enqueue)
    result = dispatch.dispatch(base, request(), dry_run=False)
    assert result["status"] == "ENQUEUED" and result["job_id"] == "job123"
    assert len(seen) == 1
    assert seen[0]["target"] == "run-1"
    assert seen[0]["goal_contract"]["approval_ref"] == "policy:owner-policy-1"


@pytest.mark.parametrize("field,edit", [
    ("run_id", "run-3"), ("project_id", "../escape"),
    ("thread_id", "wrong"), ("task", ""),
])
def test_malformed_or_over_budget_rejected(tmp_path, monkeypatch, field, edit):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    req = request()
    req[field] = edit
    with pytest.raises((ValueError, policy.PolicyDenied)):
        dispatch.check(base, req)


def test_signature_loader_denial_is_never_softened(tmp_path, monkeypatch):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    def deny(*args):
        raise policy.PolicyDenied("BAD_SIGNATURE")
    monkeypatch.setattr(dispatch.store, "for_project", deny)
    with pytest.raises(policy.PolicyDenied, match="BAD_SIGNATURE"):
        dispatch.dispatch(base, request(), dry_run=False)


def test_frozen_file_changed_rejected(tmp_path, monkeypatch):
    base, wt, _ = setup_good(tmp_path, monkeypatch)
    (wt / "tests" / "frozen.py").write_text("modified\n")
    with pytest.raises(dispatch.DispatchDenied, match="FROZEN_FILE_MISMATCH"):
        dispatch.check(base, request())


def test_tracked_generated_file_rejected(tmp_path, monkeypatch):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    old = dispatch._git
    monkeypatch.setattr(dispatch, "_git", lambda wt, *args: (
        "cache/__pycache__/source.pyc\x00" if args == ("ls-files", "-z") else old(wt, *args)))
    with pytest.raises(dispatch.DispatchDenied, match="TRACKED_GENERATED_FILES"):
        dispatch.check(base, request())


def test_feature_flag_missing_is_not_set_by_dispatch(tmp_path, monkeypatch):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    monkeypatch.delenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT")
    with pytest.raises(dispatch.DispatchDenied, match="EXECUTOR_AND_GOAL_FLAGS_REQUIRED"):
        dispatch.check(base, request())


def test_already_dispatched_run_cannot_be_restarted(tmp_path, monkeypatch):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    monkeypatch.setattr(dispatch.lifecycle, "_factory_run", lambda *args: (
        SimpleNamespace(get_state=lambda c: SimpleNamespace(
            next=("await_external_review",), values={})), {}, 1))
    with pytest.raises(dispatch.DispatchDenied, match="RUN_NOT_WAITING"):
        dispatch.check(base, request())


def test_structured_reporting_flag_required_before_any_enqueue(tmp_path, monkeypatch):
    base, _, _ = setup_good(tmp_path, monkeypatch)
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT")
    with pytest.raises(dispatch.DispatchDenied, match="STRUCTURED_EXECUTOR_REPORT_REQUIRED"):
        dispatch.check(base, request())
