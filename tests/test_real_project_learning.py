"""Deterministic, offline contract tests for real-project learning evidence."""
from __future__ import annotations

import asyncio
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from outer_loop import learning_evidence as le
from outer_loop import mcp_roles, mcp_server, nodes, promoter
from outer_loop.intelligence.store import FIESStore

SHA_A = "a" * 40
SHA_B = "b" * 40


def receipt(**overrides):
    values = {
        "project_id": "project-1",
        "source_kind": "promotion",
        "source_id": "feature/demo:bbbbbbbbbbbb",
        "milestone_kind": "gated_promotion",
        "base_sha": SHA_A,
        "head_sha": SHA_B,
        "verification": "pass",
        "independent_review": "not_run",
        "test_evidence_refs": ["test:make-test"],
        "provenance_hashes": {"candidate": SHA_B},
        "test_outcomes": {"passed": 2, "failed": 0, "skipped": 0, "total": 2},
        "created_at": "2026-11-13T00:00:00+00:00",
    }
    values.update(overrides)
    return le.build_receipt(**values)


def test_default_disabled_has_no_store_side_effect(tmp_path, monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", raising=False)
    result = le.record_receipt(tmp_path, receipt())
    assert result == {"mode": "disabled", "status": "disabled", "recorded": False}
    assert not (tmp_path / "intelligence" / "fies.sqlite3").exists()


def test_clean_success_is_not_eligible_and_never_launches(tmp_path):
    result = le.record_receipt(tmp_path, receipt(), selected_mode="observe")
    assert result["status"] == "not_eligible"
    assert result["experiment_launch"] == "not_authorized"
    row = le.query_candidates(tmp_path)["items"][0]
    assert row["handoff"]["launch_authorized"] is False
    assert row["handoff"]["production_playbook_promotion"] is False


def test_grounded_gap_requires_independent_review_then_becomes_candidate(tmp_path, monkeypatch):
    # v2 policy: budget is the trusted server env value, not the receipt field.
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_BUDGET", "1")
    finding = [{
        "kind": "verified_defect", "evidence_ref": "review:defect-7",
        "summary": "repeatable correctness defect", "source": "auditor-1",
        "independently_attributed": False,
    }]
    pending = receipt(source_id="run-1", independent_review="pending",
                      grounded_findings=finding, experiment_budget=1)
    assert le.record_receipt(tmp_path, pending, selected_mode="enabled")["status"] == "awaiting_independent_review"

    independent = receipt(
        source_id="run-2", head_sha="c" * 40, independent_review="verified",
        evaluator={"identity": "auditor-1", "evidence_ref": "review:receipt-7"},
        grounded_findings=[{**finding[0], "independently_attributed": True}], experiment_budget=1,
    )
    assert le.record_receipt(tmp_path, independent, selected_mode="enabled")["status"] == "candidate_eligible"
    eligible = le.query_candidates(tmp_path, status="candidate_eligible")["items"]
    assert len(eligible) == 1 and eligible[0]["source_id"] == "run-2"


def test_incomplete_verified_provenance_escalates(tmp_path):
    item = receipt(source_id="missing-base", base_sha=None, provenance_hashes={})
    assert le.record_receipt(tmp_path, item, selected_mode="observe")["status"] == "escalate"


def test_replay_is_idempotent_and_conflicting_evidence_fails_closed(tmp_path):
    item = receipt()
    first = le.record_receipt(tmp_path, item, selected_mode="observe")
    second = le.record_receipt(tmp_path, item, selected_mode="observe")
    assert first["receipt_id"] == second["receipt_id"]
    assert second["duplicate"] is True
    store = FIESStore(tmp_path)
    assert store.summary()["counts"]["milestone_receipts"] == 1
    assert store.summary()["counts"]["learning_decisions"] == 1
    with pytest.raises(ValueError, match="conflict"):
        store.record_milestone_receipt({**item, "verification": "fail"})


def test_concurrent_replay_creates_one_logical_record(tmp_path):
    item = receipt(source_id="concurrent")
    store = FIESStore(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(lambda _: store.record_milestone_receipt(item), range(8)))
    assert {row["receipt_id"] for row in rows} == {item["receipt_id"]}
    assert store.summary()["counts"]["milestone_receipts"] == 1


def test_safe_capture_contains_construction_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")
    result = le.safe_capture(
        tmp_path, project_id="../unsafe", source_kind="promotion", source_id="x",
        milestone_kind="gated", base_sha=SHA_A, head_sha=SHA_B, verification="pass",
    )
    assert result["status"] == "recording_failed"
    assert result["recorded"] is False


def test_keyset_pagination_is_stable_and_read_only(tmp_path):
    for i, char in enumerate("bcde"):
        item = receipt(source_id=f"source-{i}", head_sha=char * 40,
                       created_at=f"2026-11-13T00:00:0{i}+00:00")
        le.record_receipt(tmp_path, item, selected_mode="observe")
    before = FIESStore(tmp_path).summary()["counts"].copy()
    page1 = le.query_candidates(tmp_path, limit=2)
    page2 = le.query_candidates(tmp_path, limit=2, cursor=page1["next_cursor"])
    assert len(page1["items"]) == len(page2["items"]) == 2
    assert not ({x["decision_id"] for x in page1["items"]} & {x["decision_id"] for x in page2["items"]})
    assert FIESStore(tmp_path).summary()["counts"] == before


def test_report_consistency_rejects_synthetic_count_mismatch():
    item = receipt()
    decision = le.decide_eligibility(item)
    assert le.evidence_summary(item, decision, declared_total=2)["test_outcomes"]["passed"] == 2
    with pytest.raises(ValueError, match="diverge"):
        le.evidence_summary(item, decision, declared_total=20)


def test_secret_like_or_raw_evidence_is_rejected():
    with pytest.raises(ValueError, match="secret"):
        receipt(test_evidence_refs=["test:token=supersecret"])
    with pytest.raises(ValueError, match="prefix"):
        receipt(test_evidence_refs=["raw test log contents"])


def test_store_failure_is_visible_but_nonblocking(monkeypatch, tmp_path):
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")

    class BrokenStore:
        def __init__(self, *_):
            raise OSError("disk unavailable")

    monkeypatch.setattr(le, "FIESStore", BrokenStore)
    result = le.safe_record(tmp_path, receipt())
    assert result["status"] == "recording_failed"
    assert "disk unavailable" in result["error"]


def test_full_run_contract_retains_run_identity_and_pending_self_review(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace" / "p1"
    workspace.mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")
    monkeypatch.setattr(nodes.git_ops, "run_git", lambda *a, **k: SHA_A)
    state = {
        "project_id": "p1", "run_number": 7, "workspace_path": str(workspace),
        "submission": {"commit_sha": SHA_B, "submitted_at": "2026-11-13T01:00:00+00:00"},
        "task_spec": {"task_spec_id": "p1-run7-v1", "acceptance_criteria": [{"id": "ac-1"}]},
        "evaluation_findings": [{"pass": False, "reason": "defect", "evidence_ref": "internal"}],
    }
    result = nodes._capture_run_learning(state, tmp_path, verification="fail")
    assert result["recorded"] is True
    row = le.query_candidates(tmp_path)["items"][0]
    assert row["source_kind"] == "run" and row["source_id"] == "p1/run-7"
    assert row["independent_review"] == "not_run"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _fixture_repo(base: Path) -> Path:
    ws = base / "workspace" / "p1"
    ws.mkdir(parents=True)
    _git(ws, "init", "-b", "master")
    _git(ws, "config", "user.email", "test@example.invalid")
    _git(ws, "config", "user.name", "Test")
    (ws / "Makefile").write_text("test:\n\t@echo '1 test passed'\n")
    (ws / "app.txt").write_text("base\n")
    _git(ws, "add", ".")
    _git(ws, "commit", "-m", "base")
    _git(ws, "switch", "-c", "feature/good")
    (ws / "app.txt").write_text("candidate\n")
    _git(ws, "commit", "-am", "candidate")
    _git(ws, "switch", "master")
    return ws


def test_offline_gated_promotion_success_rejection_and_receipts(tmp_path, monkeypatch):
    ws = _fixture_repo(tmp_path)
    released = []
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    monkeypatch.setattr(promoter.rails, "admit_promotion", lambda *a, **k: {"run_number": 1})
    monkeypatch.setattr(promoter.rails, "release_run", lambda *a, **k: released.append(k.get("outcome")))
    monkeypatch.setattr(promoter.git_ops, "_maybe_push", lambda *a, **k: None)
    result = promoter.promote(tmp_path, "p1", "feature/good", source="local")
    assert result["status"] == "promoted"
    assert result["learning_evidence"]["status"] == "not_eligible"

    _git(ws, "switch", "-c", "feature/bad")
    (ws / "tests").mkdir()
    (ws / "tests" / "test_bad.py").write_text("import pytest\n@pytest.mark.skip\ndef test_bad(): pass\n")
    _git(ws, "add", ".")
    _git(ws, "commit", "-m", "add skipped test")
    _git(ws, "switch", "master")
    with pytest.raises(promoter.PromotionRefused, match="SENSOR"):
        promoter.promote(tmp_path, "p1", "feature/bad", source="local")
    rows = le.query_candidates(tmp_path)["items"]
    assert {row["verification"] for row in rows} == {"pass", "fail"}
    assert released == ["promoted", "failed"]


def test_mcp_candidate_query_is_read_only(tmp_path, monkeypatch):
    item = receipt()
    le.record_receipt(tmp_path, item, selected_mode="observe")
    monkeypatch.setattr(mcp_server, "BASE_DIR", tmp_path)
    before = FIESStore(tmp_path).summary()["counts"].copy()
    result = mcp_server.real_project_learning_candidates.__wrapped__(limit=10)
    assert result["read_only"] is True and len(result["items"]) == 1
    wire = asyncio.run(mcp_server.mcp.call_tool(
        "real_project_learning_candidates", {"limit": 10}
    ))
    payload = json.loads(wire[0].text)
    assert payload["read_only"] is True and payload["items"][0]["project_id"] == "project-1"
    assert FIESStore(tmp_path).summary()["counts"] == before


def test_no_forbidden_runner_and_reviewer_can_only_read_query():
    source = Path(le.__file__).read_text().lower()
    assert "subprocess" not in source
    assert "promptfoo" not in source and "opencode" not in source
    assert "real_project_learning_candidates" in mcp_roles.REVIEWER_ALLOWED_TOOLS
