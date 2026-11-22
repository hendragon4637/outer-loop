"""End-to-end *offline simulation* smoke tests for real Outer Loop modules.

The boundaries matter: Git, the LangGraph checkpointer, RAIB CAS, jobstore,
EvidenceRun and FIES are real and isolated under tmp_path. Claude execution,
Plannotator transport, OS sandbox and independent review are TEST DOUBLES.
These tests must never be reported as a live production E2E or an authorized
production acceptance. They never use external API services or real projects.
"""
from __future__ import annotations

import json
import os
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from outer_loop import (
    executor_evidence, executor_lifecycle_vnext, executor_vnext,
    git_ops, graph, job_worker, jobstore, mcp_roles,
    principal_contract_vnext, raib_chart_preview, sandbox,
)
from outer_loop.intelligence.store import FIESStore
from outer_loop.raib_evidence_vnext import extract_package, prepare_thread_evidence
from outer_loop.raib_multi_retrieval_vnext import search_multi
from outer_loop.raib_vnext import RAIBPackages


CRITERIA = ("accept-1", "accept-2")
PROJECT = "factory-smoke-fixture"


@pytest.fixture()
def offline(tmp_path, monkeypatch):
    """Local-only fixture. No real client credential or production state."""
    for variable in (
        "OUTER_LOOP_GITHUB_TOKEN", "OUTER_LOOP_GITEA_TOKEN", "OUTER_LOOP_GITEA_URL",
        "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GOOGLE_API_KEY",
    ):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setenv("OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION", "0")
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT", "0")
    monkeypatch.delenv("OUTER_LOOP_WORKER_EXTRA_TARGETS", raising=False)
    # This is a deterministic *functional* simulator, NOT proof that bwrap
    # policies or real GUI sandboxes hold on the deployed Ubuntu device.
    monkeypatch.setattr(
        sandbox, "strict_artifact_run",
        lambda argv, *, cwd, timeout: subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=timeout),
    )
    return tmp_path


def _seed_project(base: Path, project_id: str = PROJECT) -> Path:
    git_ops.init_project(base, project_id)
    task = {
        "task_spec_id": "task-1",
        "objective_summary": "Deterministic cross-role system smoke fixture",
        "confidence": "high",
        "created_at": "2026-11-20T00:00:00+00:00",
        "acceptance_criteria": [
            {"id": cid, "persona_id": "fixture", "statement": "Fixture " + cid,
             "classification": "structural"}
            for cid in CRITERIA
        ],
    }
    workspace = base / "workspace" / project_id
    git_ops.write_and_commit_outer_loop_files(
        workspace, {"backlog/task-1.json": git_ops.dump_json(task)},
        message="seed isolated smoke task")
    return workspace


def _fixture_commit(worktree: Path) -> str:
    # Only the test-created worktree is writable; this isn't a production
    # build and it does not claim to assess product quality.
    (worktree / "Makefile").write_text(
        "".join(f"{name}:\n\t@true\n"
                for name in ("install", "test", "run", "ready", "stop")),
        encoding="utf-8")
    (worktree / "AGENTS.md").write_text(
        "# TEST FIXTURE (no real agent execution)\n", encoding="utf-8")
    (worktree / "SMOKE.txt").write_text("isolated fixture", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=worktree, check=True, capture_output=True)
    subprocess.run(
        ["git", "-c", "user.name=Smoke Fixture",
         "-c", "user.email=smoke@example.invalid",
         "commit", "-m", "smoke fixture implementation"],
        cwd=worktree, check=True, capture_output=True)
    return git_ops.get_commit_sha(worktree)


def _builder_submission(commit: str, session: str = "builder-fixture") -> dict:
    return {
        "harness_used": "claude-code",  # Allowlisted enum in synthetic fixture only.,
        "commit_sha": commit, "inner_loop_gate_status": "passed",
        "submitted_at": "2026-11-20T00:01:00+00:00",
        "builder_session_id": session,
        "workflow_receipt": {
            "primary_method": "bmad",
            "selected_capabilities": ["factory-mcp", "bmad"],
            "method_status": "invoked",
            "client_invocation_ref": "simulated-client://smoke/builder",
            "preflight_evidence_ref": "simulated-probe://smoke",
        },
    }


def _review_receipt(commit: str, *, reviewer: str = "reviewer-fixture",
                    passed: tuple[bool, ...] = (True, True)) -> dict:
    return {
        "artifact_commit_sha": commit,
        "reviewer_actor": reviewer, "reviewer_session_id": reviewer,
        "review_evidence_ref": "simulated-review://smoke",
        "findings": [
            {"acceptance_criterion_id": cid, "pass": ok,
             "reason": "fixture structural check", "evidence_ref": "fixture://" + cid}
            for cid, ok in zip(CRITERIA, passed)
        ],
    }


def _graph(base: Path):
    return graph.build_graph(graph.build_checkpointer(str(base / "checkpoints.db")))


def test_smoke_01_principal_and_authority_contract(offline):
    contract = principal_contract_vnext.principal_contract()
    assert "MCP first" in contract["priority"]
    stages = {stage["stage"]: stage for stage in contract["stages"]}
    assert {"register", "references", "run_prepare", "delegate",
            "resume", "evaluate"}.issubset(stages)
    assert "run_start" in stages["run_prepare"]["tools"]
    assert "executor_vnext_enqueue" in stages["delegate"]["tools"]

    registry = Path(__file__).resolve().parents[1] / (
        "outer_loop/registries/factory_role_scope_v1.json")
    data = json.loads(registry.read_text(encoding="utf-8"))
    assert data["kind"] == "design_and_test_contract_not_acl"
    assert {"principal", "human_owner", "executor_lead", "builder", "tester",
            "internal_reviewer", "external_reviewer", "raib_curator",
            "factory_gate", "learning_observer", "bridge_integrator"} <= set(data["model"])
    assert data["model"]["external_reviewer"]["credential"].startswith("factory-reviewer")


def test_smoke_02_strict_mcp_roles_allow_and_deny(offline, monkeypatch):
    import mcp.server.auth.middleware.auth_context as auth
    reviewer = SimpleNamespace(scopes={"factory-reviewer"}, client_id="reviewer-A")
    monkeypatch.setattr(auth, "get_access_token", lambda: reviewer)
    mcp_roles.authorize_tool("run_status")
    assert mcp_roles.require_role("factory-reviewer") == "reviewer-A"
    with pytest.raises(PermissionError, match="REVIEWER_SCOPE_DENIED"):
        mcp_roles.authorize_tool("executor_vnext_enqueue")
    with pytest.raises(PermissionError, match="STRICT_ROLE_REQUIRED"):
        mcp_roles.require_role("factory-builder")
    builder = SimpleNamespace(scopes={"factory-builder"}, client_id="builder-B")
    monkeypatch.setattr(auth, "get_access_token", lambda: builder)
    assert mcp_roles.require_role("factory-builder") == "builder-B"
    with pytest.raises(PermissionError, match="BUILDER_SCOPE_DENIED"):
        mcp_roles.authorize_tool("run_submit_external_review")
    conflict = SimpleNamespace(scopes={"factory-builder", "factory-reviewer"},
                               client_id="conflicted")
    monkeypatch.setattr(auth, "get_access_token", lambda: conflict)
    with pytest.raises(PermissionError, match="role conflict"):
        mcp_roles.authorize_tool("run_status")


def test_smoke_03_graph_builder_reviewer_promote_and_fies(offline):
    workspace = _seed_project(offline)
    run_graph = _graph(offline)
    _, cfg = graph.start_run(
        run_graph, project_id=PROJECT, run_number=1, base_dir=offline,
        task_spec_id="task-1", enable_evaluation_plan=False)
    assert run_graph.get_state(cfg).next == ("await_inner_loop",)
    worktree = offline / "worktrees" / PROJECT / "run-1"
    sha = _fixture_commit(worktree)

    with pytest.raises(ValueError, match="strict builder submission rejected"):
        graph.resume_run(run_graph, cfg, {
            "harness_used": "simulator", "commit_sha": sha,
            "inner_loop_gate_status": "passed", "submitted_at": "test"})
    invalid = _builder_submission(sha) | {"harness_used": "simulated-client"}
    with pytest.raises(ValueError, match="supported approved client"):
        graph.resume_run(run_graph, cfg, invalid)
    assert run_graph.get_state(cfg).next == ("await_inner_loop",)
    graph.resume_run(run_graph, cfg, _builder_submission(sha))
    assert run_graph.get_state(cfg).next == ("await_external_review",)
    with pytest.raises(ValueError, match="external review rejected"):
        graph.resume_external_review(
            run_graph, cfg, _review_receipt(sha, reviewer="builder-fixture"))
    graph.resume_external_review(run_graph, cfg, _review_receipt(sha))
    state = run_graph.get_state(cfg).values
    assert state["outcome"] == "promoted"
    assert subprocess.run(
        ["git", "merge-base", "--is-ancestor", sha, "master"],
        cwd=workspace, capture_output=True).returncode == 0
    events = FIESStore(offline).list_events(
        event_type="outer_loop.external_review_completed")
    assert events and events[0]["artifact_id"] == sha
    # FIES/REA observe mode records a candidate/decision; no experiment starts.
    from outer_loop import learning_evidence
    rows = learning_evidence.query_candidates(offline)["items"]
    assert len(rows) == 1
    assert rows[0]["status"] == "not_eligible"


def test_smoke_04_external_review_failure_does_not_promote(offline):
    workspace = _seed_project(offline, "smoke-failure")
    g = _graph(offline)
    _, cfg = graph.start_run(
        g, project_id="smoke-failure", run_number=1, base_dir=offline,
        task_spec_id="task-1", enable_evaluation_plan=False)
    sha = _fixture_commit(offline / "worktrees" / "smoke-failure" / "run-1")
    graph.resume_run(g, cfg, _builder_submission(sha))
    graph.resume_external_review(
        g, cfg, _review_receipt(sha, passed=(True, False)))
    state = g.get_state(cfg).values
    assert state["outcome"] == "escalated"
    assert state["escalation"]["trigger_reason"] == "strict_external_review_failed"
    assert subprocess.run(
        ["git", "merge-base", "--is-ancestor", sha, "master"],
        cwd=workspace, capture_output=True).returncode != 0


def test_smoke_05_durable_executor_job_with_mock_transport(offline, monkeypatch):
    _seed_project(offline)
    g = _graph(offline)
    _, cfg = graph.start_run(
        g, project_id=PROJECT, run_number=1, base_dir=offline,
        task_spec_id="task-1", enable_evaluation_plan=False)
    worktree = offline / "worktrees" / PROJECT / "run-1"
    _fixture_commit(worktree)
    monkeypatch.setattr(executor_vnext, "ensure_account", lambda: None)
    called = {"count": 0, "messages": []}

    def fake_claude(command, cwd, events, timeout):
        # Executing a Claude subprocess is forbidden in this offline smoke.
        assert Path(cwd).resolve() == worktree.resolve()
        called["count"] += 1
        events.write_text('{"type":"result","session_id":"fixture-123","result":"fixture completed","is_error":false}\n')
        return {"exit_code": 0, "session_id": "fixture-123",
                "result": "fixture completed\nOUTER_LOOP_REPORT: {\"status\":\"COMPLETE\",\"head_sha\":\"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\",\"tests\":{\"command\":\"make test\",\"summary\":\"Ran 8 tests OK\"}}", "is_error": False, "event_bytes": events.stat().st_size}

    def fake_plannotator(cli, session, action, payload):
        if action == "send_message":
            called["messages"].append({"id": "msg_fixture123", "body": payload["body"]})
            assert all("raw/" not in a for a in payload["attachments"])
            return {"message_id": "msg_fixture123"}
        assert action == "read_thread"
        return {"thread": {"messages": called["messages"]}}

    monkeypatch.setattr(executor_vnext, "_run_claude", fake_claude)
    monkeypatch.setattr(executor_vnext, "worktree_state", lambda ws: ("a" * 40, False))
    monkeypatch.setattr(executor_vnext, "trusted_make_test", lambda ws, sha, **k: {"pass": True, "tests_run": 8, "returncode": 0})
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT", "1")
    monkeypatch.setattr(executor_evidence, "_plannotator", fake_plannotator)
    a = executor_vnext.enqueue(
        offline, project_id=PROJECT, run_id="run-1", target="run-1",
        task="build isolated fixture", thread_id="msg_fixturethread")
    b = executor_vnext.enqueue(
        offline, project_id=PROJECT, run_id="run-1", target="run-1",
        task="build isolated fixture", thread_id="msg_fixturethread")
    assert a["job_id"] == b["job_id"] and b["deduplicated"] is True
    claimed = jobstore.claim(offline, "smoke-worker", 90)
    assert claimed["job_id"] == a["job_id"]
    assert job_worker.run_one(
        offline, claimed, "smoke-worker", lease_s=90, heartbeat_s=0.05) == "done"
    result = jobstore.get(offline, a["job_id"])
    assert result["status"] == "done"
    assert result["result"]["status"] == "SELF_EVALUATED_PASS"
    assert called["count"] == 1
    assert result["result"]["publication"] == "MESSAGE_READ_BACK"
    # This is only self-evaluation, not an actual factory acceptance.
    assert g.get_state(cfg).next == ("await_inner_loop",)
    evidence = executor_evidence.EvidenceRun(offline, PROJECT, "run-1")
    assert evidence.verify()["verified"] >= 2
    assert evidence.manifest()["status"] == "SELF_EVALUATED_PASS"
    assert executor_vnext.enqueue(
        offline, project_id=PROJECT, run_id="run-1", target="run-1",
        task="build isolated fixture", thread_id="msg_fixturethread")["deduplicated"]


def test_smoke_06_job_fencing_and_replay(offline):
    j = jobstore.enqueue(
        offline, "raib_vnext_preprocess",
        {"project_id": "factory-smoke", "package_id": "pkg-fixture"},
        key="offline-smoke-fence", max_attempts=1)
    claimed = jobstore.claim(offline, "worker-A", 60)
    assert claimed["job_id"] == j["job_id"]
    assert not jobstore.finish(
        offline, j["job_id"], "worker-other", claimed["fence"],
        status="done", result={"bad": True})
    assert jobstore.heartbeat(
        offline, j["job_id"], "worker-A", claimed["fence"], 60)
    assert jobstore.finish(
        offline, j["job_id"], "worker-A", claimed["fence"],
        status="done", result={"ok": True})
    assert not jobstore.finish(
        offline, j["job_id"], "worker-A", claimed["fence"],
        status="done", result={"duplicate": True})
    assert jobstore.get(offline, j["job_id"])["result"] == {"ok": True}


def test_smoke_07_raib_ingest_extraction_retrieval_pending(offline):
    root = offline / "reference_bank"
    root.mkdir()
    bank = RAIBPackages(root)
    archive = offline / "vetted-fixture.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("model.gltf", json.dumps({
            "asset": {"version": "2.0"}, "scenes": [{}],
            "nodes": [{}, {}], "meshes": [{}], "animations": []}))
        bundle.writestr("notes.txt", "Synthetic local data, no executed source.")
    record = bank.ingest_zip(
        archive, title="Smoke Dashboard Fixture",
        description="dashboard chart synthetic reference", source_url="owner-upload:smoke",
        source_revision="v1", license="CC0", rights_confirmed=True,
        tags="analytics dashboard")
    assert record["quality_status"] == "PENDING"
    assert bank.verify(record["package_id"])["verified"] == 2
    extraction = extract_package(offline, record["package_id"], persist=True)
    assert extraction["quality_verdict"] == "NOT_EVALUATED"
    assert extraction["independent_review"] is False
    structural = next(x for x in extraction["inspected_members"]
                      if x["path"].endswith(".gltf"))
    assert structural["gltf_counts"]["nodes"] == 2
    again = extract_package(offline, record["package_id"], persist=True)
    assert extraction["receipt_sha256"] == again["receipt_sha256"]
    assert bank.get(record["package_id"])["quality_status"] == "PENDING"
    intents = [
        {"category": "Analytics Dashboard", "queries": ["dashboard"]},
        {"category": "Missing Category", "queries": ["absent-smoke-zxyz"]},
    ]
    result = search_multi(root, intents)
    assert result["groups"][0]["coverage"] == "FOUND"
    assert result["groups"][1]["coverage"] == "GAP"
    assert "Missing Category" in result["missing_categories"]
    approved_only = search_multi(root, intents, approved_only=True)
    assert approved_only["groups"][0]["coverage"] == "GAP"
    pack = prepare_thread_evidence(offline, intents)
    assert pack["gui_verified"] is False
    assert all(not row["authentic_preview_attached"] for row in pack["coverage"])
    assert Path(pack["manifest"]).is_file()


def test_smoke_08_chart_external_data_rejected_offline(offline):
    safe = {
        "$schema": "https://vega.github.io/schema/vega/v5.json",
        "data": [{"name": "table", "values": [{"x": "a", "y": 4}]}],
        "marks": [],
    }
    assert raib_chart_preview._spec(json.dumps(safe).encode())[1] == "vega"
    malicious = {**safe, "data": [{"name": "table",
                                    "url": "https://untrusted.example/data.json"}]}
    with pytest.raises(ValueError, match="external chart dependencies"):
        raib_chart_preview._spec(json.dumps(malicious).encode())


def test_smoke_09_lifecycle_handoff_fails_closed(offline):
    # The connector has NOT proved cryptographic or server-side provenance
    # of the approval/test references and must remain feature-disabled.
    with pytest.raises(RuntimeError, match="disabled"):
        executor_lifecycle_vnext.handoff(
            offline, "fake-job", gate="passed",
            expected_commit_sha="a" * 40, gate_evidence_ref="caller-claim",
            approval_ref="caller-claim", evidence_manifest_sha256="a" * 64)
    assert os.getenv("OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT") == "0"


def test_smoke_10_north_star_and_playbook_admission(offline, monkeypatch):
    """Real North Star edit and explicit playbook gate in disposable Git."""
    from outer_loop import backlog_graph, playbook_activation as activation
    from outer_loop.intelligence import dependency_placement as placement

    workspace = _seed_project(offline, "smoke-intake")
    north_star = {
        "purpose": "Verify the isolated factory lifecycle",
        "stakeholders": [
            {"id": "persona", "name": "Fixture Owner", "role": "owner",
             "disposition": "neutral"}],
        "capabilities": [
            {"id": "cap-1", "statement": "Build and verify a fixture"}],
        "acceptance_criteria": [
            {"id": "north-1", "persona_id": "persona",
             "target_id": "cap-1", "statement": "Fixture passes",
             "classification": "structural"}],
    }
    result = backlog_graph.update_north_star(
        offline, "smoke-intake", north_star)
    assert result["purpose"] == north_star["purpose"]
    assert git_ops.get_commit_sha(workspace)
    draft = backlog_graph.build_backlog_graph(
        backlog_graph.build_backlog_checkpointer(str(offline / "backlog.db")))
    _, cfg = backlog_graph.start_backlog_draft(
        draft, project_id="smoke-intake", base_dir=offline)
    assert draft.get_state(cfg).next == ("await_elicitation",)

    monkeypatch.setenv("OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION", "1")
    with pytest.raises(activation.ActivationRefused, match="PLAYBOOK_ACTIVATION_REQUIRED"):
        activation.require(offline, "smoke-intake", "task-1")

    catalog = json.loads(placement.DEFAULT_MANIFEST.read_text())
    identities = {row["id"]: row for row in catalog["capabilities"]}
    selected = ("factory-mcp", "bmad")
    observations = {"observations": [
        {"capability_id": cid,
         "installation_host": identities[cid]["installation_host"],
         "execution_host": identities[cid]["execution_host"],
         "invocation_host": identities[cid]["invocation_host"],
         "readiness_probe": identities[cid]["readiness_probe"],
         "status": "pass", "evidence": "simulated-probe://" + cid,
         "verified_by": "external-client-attested"}
        for cid in selected]}
    proposal = activation.propose(
        offline, "smoke-intake", "task-1", domain="software_engineering",
        primary_method="bmad", selected_capabilities=list(selected),
        observations=observations, command="/bmad",
        command_discovery_ref="simulated-client://smoke/commands",
        rationale="factory smoke deterministic test")
    with pytest.raises(activation.ActivationRefused):
        activation.record_invocation(
            offline, "smoke-intake", "task-1", command="/bmad",
            invocation_ref="simulated-client://smoke/invocation",
            client="simulated-claude-desktop")
    activation.approve(
        offline, "smoke-intake", "task-1",
        proposal_sha256=proposal["proposal_sha256"], command="/bmad",
        approved_by="Simulated owner (NOT real approval)")
    activation.record_invocation(
        offline, "smoke-intake", "task-1", command="/bmad",
        invocation_ref="simulated-client://smoke/invocation",
        client="simulated-claude-desktop")
    assert activation.require(offline, "smoke-intake", "task-1")["status"] == "activated"
    g = _graph(offline)
    _, run_cfg = graph.start_run(
        g, project_id="smoke-intake", run_number=1, base_dir=offline,
        task_spec_id="task-1", enable_evaluation_plan=False)
    assert g.get_state(run_cfg).next == ("await_inner_loop",)
