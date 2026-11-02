"""Focused tests for FIES persistence and safety invariants.

Load the module by file path so these tests can be run even when optional
LangGraph runtime dependencies are not installed in a packaging environment.
"""
import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).parents[1] / "outer_loop" / "intelligence" / "store.py"
spec = importlib.util.spec_from_file_location("fies_store_under_test", MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
FIESStore = module.FIESStore


def test_event_capture_and_payload_hash(tmp_path):
    store = FIESStore(tmp_path)
    event = store.record_event("run.finished", {"ok": True}, project_id="p", run_id="p/run-1")
    loaded = store.list_events()[0]
    assert loaded["event_id"] == event["event_id"]
    assert loaded["payload"] == {"ok": True}
    assert len(loaded["payload_sha256"]) == 64


def test_dataset_publication_is_immutable_and_requires_provenance(tmp_path):
    store = FIESStore(tmp_path)
    with pytest.raises(ValueError, match="source.type"):
        store.publish_dataset("core", "1.0.0", "test", [{"case_id": "c1", "inputs": {}}])
    manifest = store.publish_dataset("core", "1.0.0", "test", [{
        "case_id": "c1", "source": {"type": "human_authored"}, "inputs": {"task": "x"}
    }])
    assert manifest["record_count"] == 1
    with pytest.raises(FileExistsError):
        store.publish_dataset("core", "1.0.0", "test", [{
            "case_id": "c1", "source": {"type": "human_authored"}, "inputs": {"task": "x"}
        }])


def test_assessments_are_append_only_and_agreement_is_descriptive(tmp_path):
    store = FIESStore(tmp_path)
    first = store.add_assessment(case_id="c1", reviewer_id="r1", expertise="stats",
                                 dimension="validity", decision="accept", confidence=.8)
    second = store.add_assessment(case_id="c1", reviewer_id="r1", expertise="stats",
                                  dimension="validity", decision="reject", confidence=.6,
                                  supersedes=first["assessment_id"])
    store.add_assessment(case_id="c1", reviewer_id="r2", expertise="research",
                         dimension="validity", decision="reject", confidence=.9)
    report = store.agreement_report("c1", "validity")
    assert len(store.assessments_for_case("c1")) == 3
    assert report["decision_counts"] == {"reject": 2}
    assert report["unanimous"] is True
    assert "not evidence of correctness" in report["interpretation"]


def test_experiment_approval_requires_all_gates(tmp_path):
    store = FIESStore(tmp_path)
    store.publish_dataset("core", "1.0.0", "test", [{
        "case_id": "c1", "source": {"type": "verified"}, "inputs": {"task": "x"}
    }])
    exp = store.record_experiment(name="safe change", baseline_ref="a", candidate_ref="b",
        dataset_id="core", dataset_version="1.0.0", metrics={"pass_rate": 1.0},
        gate={"required_checks": ["tests", "holdout"], "checks": {"tests": True, "holdout": False}})
    with pytest.raises(PermissionError):
        store.approve_experiment(exp["experiment_id"], approver="human", rationale="reviewed", decision="approved")


def test_candidate_drafts_are_not_published_gold_cases(tmp_path):
    store = FIESStore(tmp_path)
    store.record_event("inner_loop.run_submitted", {"domain": ["software"]})
    cases = store.draft_cases_from_events()
    assert cases[0]["review"]["status"] == "unreviewed_candidate"
    assert cases[0]["expectations"] is None
    assert "needs-curation" in cases[0]["tags"]


def test_experiment_approval_records_human_authority(tmp_path):
    store = FIESStore(tmp_path)
    store.publish_dataset("core", "1.0.0", "test", [{
        "case_id": "c1", "source": {"type": "verified"}, "inputs": {"task": "x"}
    }])
    exp = store.record_experiment(name="candidate", baseline_ref="a", candidate_ref="b",
        dataset_id="core", dataset_version="1.0.0", metrics={"score": 1},
        gate={"required_checks": ["tests", "holdout"], "checks": {"tests": True, "holdout": True}})
    result = store.approve_experiment(exp["experiment_id"], approver="maintainer",
                                      rationale="reviewed evidence", decision="approved")
    assert result["decision"] == "approved"
    assert store.summary()["counts"]["approvals"] == 1
    with pytest.raises(PermissionError):
        store.approve_experiment(exp["experiment_id"], approver="maintainer",
                                 rationale="second approval", decision="approved")


def test_dataset_id_cannot_escape_storage_root(tmp_path):
    store = FIESStore(tmp_path)
    with pytest.raises(ValueError, match="safe"):
        store.publish_dataset("../escape", "1.0.0", "test", [{
            "case_id": "c1", "source": {"type": "verified"}, "inputs": {}
        }])
