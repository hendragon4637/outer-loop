"""Handoff contract denial tests; source-only, no live role token attestation."""
import pytest
from outer_loop import executor_lifecycle_vnext as lv


SHA = "a" * 40
HASH = "b" * 64


def _handoff(tmp_path, **kwargs):
    params = dict(gate="passed", expected_commit_sha=SHA,
                  gate_evidence_ref="test:real-check-output",
                  approval_ref="plannotator:approved-specific-manifest",
                  evidence_manifest_sha256=HASH,
                  authenticated_builder="approved-builder-session")
    params.update(kwargs)
    return lv.handoff(tmp_path, "job1", **params)


def test_missing_workflow_receipt_rejected_before_run_lookup(monkeypatch, tmp_path):
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT", "1")
    with pytest.raises(ValueError, match="workflow_receipt"):
        _handoff(tmp_path)


def test_strict_requires_authenticated_builder(monkeypatch, tmp_path):
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    with pytest.raises(ValueError, match="authenticated"):
        _handoff(tmp_path, authenticated_builder=None,
                 workflow_receipt={"primary_method": "bmad"})


def test_strict_validates_method_before_checkpoint_mutation(monkeypatch, tmp_path):
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(lv, "inspect_handoff", lambda *args: {
        "can_handoff": True, "commit_sha": SHA,
    })
    monkeypatch.setattr(lv.jobstore, "get", lambda *args: {
        "args": {"project_id": "canary", "run_id": "run2", "target": "run-2"},
        "result": {"status": "SELF_EVALUATED_PASS"},
    })
    manifest = tmp_path / "executor-evidence" / "canary" / "run2" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("{}")
    class Evidence:
        def __init__(self, *args): pass
        def verify(self): return {"manifest_sha256": HASH}
    monkeypatch.setattr(lv, "EvidenceRun", Evidence)
    monkeypatch.setattr(lv, "_factory_run", lambda *args: (_NoGraph(), {}, 2))
    called = []
    monkeypatch.setattr(lv.graph_mod, "resume_run", lambda *args: called.append(True))
    with pytest.raises(ValueError, match="primary_method"):
        _handoff(tmp_path, workflow_receipt={"bogus": "not a method"})
    assert called == []


class _NoGraph:
    pass
