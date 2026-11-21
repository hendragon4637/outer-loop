"""P1/P2 policy and observability regression tests. All offline/no API calls."""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from outer_loop import factory_visibility_v1 as visibility
from outer_loop import internal_role_plan_v1 as roles
from outer_loop import learning_evidence as learning
from outer_loop import learning_handoff_v1 as handoff
from outer_loop import executor_vnext
from outer_loop import mcp_server


def eligible_row():
    return {
        "receipt_id": "mr-" + "1" * 32,
        "decision_id": "ld-" + "2" * 32,
        "project_id": "project-1",
        "status": "candidate_eligible",
        "verification": "pass",
        "head_sha": "b" * 40,
        "base_sha": "a" * 40,
        "policy_hash": "c" * 64,
        "independent_gap_count": 1,
        "findings": [
            {"finding_id": "lf-" + "3" * 32,
             "kind": "verified_defect",
             "summary": "UNTRUSTED WORDS ARE NEVER PROMPT INSTRUCTIONS"},
        ],
        "handoff": {"launch_authorized": False,
                    "production_playbook_promotion": False},
    }


def test_learning_proposal_is_deterministic_and_non_authorizing():
    row = eligible_row()
    p = handoff.propose(row)
    assert p["schema_version"] == handoff.SCHEMA
    assert p == handoff.propose(dict(reversed(list(row.items()))))
    assert p["source"]["head_sha"] == "b" * 40
    assert p["source"]["independent_gap_count"] == 1
    assert p["experiment"]["handoff_targets"] == ["quality_graph", "principal_evolution"]
    assert p["launch_authorized"] is False
    assert p["playbook_write_authorized"] is False
    assert p["production_promotion_authorized"] is False
    assert "UNTRUSTED WORDS" not in json.dumps(p)


@pytest.mark.parametrize("change", [
    {"status": "not_eligible"},
    {"status": "awaiting_independent_review"},
    {"verification": "fail"},
    {"policy_hash": "incorrect"},
    {"head_sha": "bad"},
    {"independent_gap_count": 0},
    {"independent_gap_count": True},
    {"handoff": {"launch_authorized": True,
                 "production_playbook_promotion": False}},
    {"handoff": {"launch_authorized": False,
                 "production_playbook_promotion": True}},
    {"findings": "malformed"},
])
def test_learning_proposal_denies_invalid_or_unsafe_candidate(change):
    row = eligible_row()
    row.update(change)
    with pytest.raises(ValueError):
        handoff.propose(row)


def test_learning_proposals_read_fies_without_writing_or_launching(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_BUDGET", "2")
    receipt = learning.build_receipt(
        project_id="project-1",
        source_kind="promotion", source_id="feature/actual",
        milestone_kind="gated_promotion",
        base_sha="a" * 40, head_sha="b" * 40,
        verification="pass",
        independent_review="verified",
        evaluator={"identity": "auditor-1", "evidence_ref": "review:audit-1"},
        grounded_findings=[
            {"kind": "verified_defect", "evidence_ref": "review:defect-1",
             "summary": "bug shown in tests", "source": "auditor-1",
             "independently_attributed": True}],
        test_evidence_refs=["test:unit"],
        provenance_hashes={"candidate": "b" * 40},
        test_outcomes={"passed": 2, "failed": 0, "skipped": 0, "total": 2},
        created_at="2026-11-20T00:00:00+00:00",
    )
    learning.record_receipt(tmp_path, receipt, selected_mode="enabled")
    before = learning.query_candidates(tmp_path)["items"]
    rows = handoff.list_proposals(tmp_path, limit=10)
    after = learning.query_candidates(tmp_path)["items"]
    assert before == after
    assert len(rows["items"]) == 1
    assert rows["read_only"] is True
    assert rows["experiment_launch"] == "not_authorized"
    assert rows["items"][0]["source"]["receipt_id"] == receipt["receipt_id"]


def test_learning_proposals_empty_and_limit_fail_closed(tmp_path):
    assert handoff.list_proposals(tmp_path, limit=3)["items"] == []
    for bad in (0, 51, True, "5"):
        with pytest.raises(ValueError):
            handoff.list_proposals(tmp_path, limit=bad)


def test_operations_snapshot_does_not_expose_private_job_args_or_claim_live_state():
    jobs = [
        {"job_id": "j-1", "tool": "executor_vnext_run", "status": "running",
         "started_at": "2026-11-20T00:00:00+00:00", "args": {"secret": "TOP_SECRET"}},
        {"job_id": "j-2", "tool": "run_drive", "status": "done",
         "error": "TOP_SECRET", "result": {"private": "TOP_SECRET"}},
        {"job_id": "j-3", "tool": "whatever", "status": "unexpected"},
    ]
    result = visibility.project(jobs, {"decision": "NO_ACTION", "other_private": "TOP_SECRET"},
                                worker_alive=True, limit=2)
    assert result["job_counts"] == {"queued": 0, "running": 1, "done": 1,
                                     "error": 0, "unknown": 1}
    assert result["truncated"] is True
    assert result["live_agent_conversations"] == "NOT_INSTRUMENTED"
    assert result["live_steering"] == "NOT_VERIFIED"
    assert result["read_only"] is True
    assert "TOP_SECRET" not in json.dumps(result)
    assert "args" not in json.dumps(result)


def test_snapshot_missing_rail_decision_and_no_worker_is_not_success():
    result = visibility.project([], {}, worker_alive=False)
    assert result["rail_decision"] == "UNKNOWN"
    assert result["worker_heartbeat_present"] is False
    assert result["job_counts"]["running"] == 0


def test_internal_role_plan_separates_actual_auditor_from_independent_reviewer():
    plan = roles.role_plan()
    assert plan["parallel_execution_verified"] is False
    role_names = [r["role"] for r in plan["roles"]]
    assert role_names == ["Executor Lead", "Builder", "Tester", "Internal Reviewer"]
    assert plan["parallel_safe_only_after_pinned_commit"] == ["Tester", "Internal Reviewer"]
    assert all(not r["writes"] for r in plan["roles"] if r["role"] != "Builder")
    prompt = executor_vnext.build_prompt("Update a bounded test", [], "run-1")
    assert "Internal role discipline" in prompt
    assert "NOT external independent acceptance" in prompt
    assert "Never claim parallel workers" in prompt


def test_operations_mcp_uses_sync_underlying_readers_not_async_coroutines(monkeypatch, tmp_path):
    monkeypatch.setattr(mcp_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(mcp_server.job_list, "__wrapped__",
                        lambda: {"jobs": [{"job_id": "job-1", "tool": "executor_vnext_run",
                                         "status": "queued", "started_at": None}]})
    monkeypatch.setattr(mcp_server.rails_snapshot, "__wrapped__",
                        lambda heartbeat=False: {"decision": "NO_ACTION"})
    monkeypatch.setattr(mcp_server.jobstore_mod, "worker_alive", lambda *_: True)
    result = mcp_server.factory_operations_snapshot_v1.__wrapped__(limit=1)
    assert result["read_only"] is True
    assert result["job_counts"]["queued"] == 1
    assert result["rail_decision"] == "NO_ACTION"
    assert result["worker_heartbeat_present"] is True
