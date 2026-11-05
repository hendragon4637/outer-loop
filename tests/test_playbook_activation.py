"""Human-guided playbook activation v1 — no live Claude or device required."""
import json

import pytest

from outer_loop import graph, playbook_activation as act
from outer_loop.intelligence import dependency_placement as placement


def _seed(tmp_path):
    base = tmp_path
    path = base / "workspace" / "demo" / ".outer_loop" / "backlog" / "task-1.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"task_spec_id":"task-1","objective_summary":"Demo"}')
    return base, path


def _obs(selected):
    manifest = json.loads(placement.DEFAULT_MANIFEST.read_text())
    idx = {item["id"]: item for item in manifest["capabilities"]}
    return {"observations": [
        {
            "capability_id": cid,
            "installation_host": idx[cid]["installation_host"],
            "execution_host": idx[cid]["execution_host"],
            "invocation_host": idx[cid]["invocation_host"],
            "readiness_probe": idx[cid]["readiness_probe"],
            "status": "pass", "evidence": f"probe:{cid}", "verified_by": "external-client-attested",
        } for cid in selected
    ]}


def _proposal(base):
    return act.propose(
        base, "demo", "task-1", domain="software_engineering",
        primary_method="bmad", selected_capabilities=["factory-mcp", "bmad"],
        observations=_obs(["factory-mcp", "bmad"]),
        command="/bmad", command_discovery_ref="claude-ui-command-list:1",
        rationale="complex software workflow",
    )


def test_explicit_human_activation_happy_path_and_provenance(tmp_path, monkeypatch):
    base, _ = _seed(tmp_path)
    monkeypatch.setenv("OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION", "1")
    with pytest.raises(act.ActivationRefused, match="PLAYBOOK_ACTIVATION_REQUIRED"):
        act.require(base, "demo", "task-1")
    p = _proposal(base)
    with pytest.raises(act.ActivationRefused, match="approval"):
        act.record_invocation(base, "demo", "task-1", command="/bmad", invocation_ref="trace:1", client="claude-desktop")
    with pytest.raises(act.ActivationRefused, match="match"):
        act.approve(base, "demo", "task-1", proposal_sha256="deadbeef", command="/bmad", approved_by="Reviewer")
    act.approve(base, "demo", "task-1", proposal_sha256=p["proposal_sha256"], command="/bmad", approved_by="Human Tester")
    with pytest.raises(act.ActivationRefused, match="PLAYBOOK_ACTIVATION_REQUIRED"):
        act.require(base, "demo", "task-1")
    with pytest.raises(act.ActivationRefused, match="command"):
        act.record_invocation(base, "demo", "task-1", command="/wrong", invocation_ref="trace:1", client="claude-desktop")
    act.record_invocation(base, "demo", "task-1", command="/bmad", invocation_ref="trace:1", client="claude-desktop")
    record = act.require(base, "demo", "task-1")
    assert record["status"] == "activated"
    assert record["invocation"]["verification"] == "client-attested-unverified"
    assert record["human_approval"]["command"] == "/bmad"
    from outer_loop.intelligence.store import FIESStore
    events = FIESStore(base).list_events(event_type="playbook_activation.activated")
    assert events and events[0]["payload"]["proposal_sha256"] == p["proposal_sha256"]


def test_stale_backlog_invalidates_approved_activation(tmp_path, monkeypatch):
    base, task = _seed(tmp_path)
    monkeypatch.setenv("OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION", "1")
    p = _proposal(base)
    act.approve(base, "demo", "task-1", proposal_sha256=p["proposal_sha256"], command="/bmad", approved_by="Human Tester")
    act.record_invocation(base, "demo", "task-1", command="/bmad", invocation_ref="trace:1", client="claude-desktop")
    task.write_text('{"task_spec_id":"task-1","objective_summary":"Changed requirements"}')
    with pytest.raises(act.ActivationRefused, match="PLAYBOOK_ACTIVATION_STALE"):
        act.require(base, "demo", "task-1")


def test_wrong_domain_and_two_primary_workflows_refused(tmp_path):
    base, _ = _seed(tmp_path)
    with pytest.raises(act.ActivationRefused, match="exactly one"):
        act.propose(base, "demo", "task-1", domain="software_engineering",
                    primary_method="bmad", selected_capabilities=["bmad", "matt-pocock-skills"],
                    observations=_obs(["bmad", "matt-pocock-skills"]),
                    command="/bmad", command_discovery_ref="ui:1", rationale="bad")
    with pytest.raises(act.ActivationRefused, match="preflight"):
        act.propose(base, "demo", "task-1", domain="ux_product_design",
                    primary_method="matt-pocock-skills", selected_capabilities=["matt-pocock-skills"],
                    observations=_obs(["matt-pocock-skills"]),
                    command="/bmad", command_discovery_ref="ui:1", rationale="wrong domain")


def test_no_fabricated_command_and_no_repeat_approval(tmp_path):
    base, _ = _seed(tmp_path)
    for command in ("bmad", "", "/bmad something"):
        with pytest.raises(act.ActivationRefused, match="command"):
            act.propose(base, "demo", "task-1", domain="software_engineering",
                        primary_method="bmad", selected_capabilities=["bmad"],
                        observations=_obs(["bmad"]), command=command,
                        command_discovery_ref="ui:1", rationale="test")
    p = _proposal(base)
    act.approve(base, "demo", "task-1", proposal_sha256=p["proposal_sha256"], command="/bmad", approved_by="Human Tester")
    with pytest.raises(act.ActivationRefused, match="immutable"):
        _proposal(base)


def test_gate_checked_before_run_lock_or_worktree_creation(tmp_path, monkeypatch):
    base, _ = _seed(tmp_path)
    monkeypatch.setenv("OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION", "1")
    def forbidden(*args, **kwargs):
        pytest.fail("Run admission or worktree must not be touched before activation")
    monkeypatch.setattr(graph.rails, "admit_run_start", forbidden)
    monkeypatch.setattr(graph.git_ops, "create_run", forbidden)
    with pytest.raises(act.ActivationRefused, match="PLAYBOOK_ACTIVATION_REQUIRED"):
        graph.start_run(object(), project_id="demo", run_number=1, base_dir=base, task_spec_id="task-1")


def test_disabled_by_default_preserves_old_calls(tmp_path, monkeypatch):
    base, _ = _seed(tmp_path)
    monkeypatch.delenv("OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION", raising=False)
    assert act.require(base, "demo", "task-1") is None


def test_pack_manifest_integrity_checked_before_proposal(tmp_path, monkeypatch):
    base, _ = _seed(tmp_path)
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / "PRINCIPAL_CORE_OPERATIONS.md").write_text("changed")
    (pack / "MANIFEST.json").write_text(json.dumps({
        "files": {"PRINCIPAL_CORE_OPERATIONS.md": "0" * 64}
    }))
    monkeypatch.setattr(placement, "DEFAULT_MANIFEST", pack / "MANIFEST.json")
    with pytest.raises(act.ActivationRefused, match="PLAYBOOK_PACK_INTEGRITY_FAILED"):
        _proposal(base)


def test_identifier_traversal_rejected(tmp_path):
    with pytest.raises(act.ActivationRefused, match="identifier"):
        act.get(tmp_path, "../escape", "task-1")
