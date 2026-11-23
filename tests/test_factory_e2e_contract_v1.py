"""Isolated true graph/policy/jobstore E2E canary; scripted Executor and MCP channel.

Production acceptance is NOT claimed. External Claude, systemd, network MCP,
and Owner workstation signatures are intentionally not present.
"""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from outer_loop import attempt_ledger_v1 as attempts, principal_approved_dispatch_v1 as dispatch
from outer_loop import autonomy_daemon_v1 as dm, jobstore
from outer_loop.executor_evidence import EvidenceRun, digest
from test_autonomy_daemon_v1 import lab, _events, BMAD
from test_autonomy_lifecycle_v1 import GOOD, PID


H = "a" * 64


def completed(lab, run_id, target, head, *, bmad=False, approval="policy:autonomy-smoke-inventory-v1-policy",
              job=None, roles=True):
    if job is None:
        args = {"project_id": PID, "run_id": run_id, "target": target, "task": "canary",
                "thread_id": "msg_thread123", "playbooks": [BMAD["name"]] if bmad else [],
                "timeout_s": 900, "max_turns": 20, "resume_session_id": "",
                "goal_contract": {"approval_ref": approval, "run_id": run_id, "thread_id": "msg_thread123"}}
        job = jobstore.enqueue(lab.base, "executor_vnext_run", args, key=f"canary:{run_id}")
    claim = jobstore.claim(lab.base, "test-worker", 60)
    assert claim["job_id"] == job["job_id"]
    ev = EvidenceRun(lab.base, PID, run_id)
    ev.record_bytes("raw/claude-events.jsonl", _events(roles), "agent_event_stream")
    ev.record_bytes("task.json", json.dumps({"playbooks": [BMAD] if bmad else []}).encode(), "task")
    verdict = {"status": "SELF_EVALUATED_PASS", "report": {"head_sha": head}}
    if bmad:
        verdict["report"]["bmad"] = {"steps_completed": list(dm.exv.BMAD_STEPS)}
    ev.record_bytes("report.json", json.dumps(verdict).encode(), "executor_report_verdict")
    ev.set_status("SELF_EVALUATED_PASS")
    jobstore.finish(lab.base, claim["job_id"], "test-worker", claim["fence"], status="done",
                    result={"status": "SELF_EVALUATED_PASS", "run_id": run_id,
                            "evidence_manifest_sha256": digest(ev.manifest_path.read_bytes())})
    return job["job_id"]


def request(lab, run="run-1-a1", target="run-1"):
    return {
        "schema_version": dispatch.SCHEMA, "project_id": PID,
        "run_id": run, "target_run_id": target,
        "thread_id": "msg_thread123", "task": "Review existing work and emit genuine BMAD evidence. Do not rewrite implementation.",
        "timeout_s": 900, "max_turns": 20, "playbooks": ["bmad-headless-code-review"],
        "goal_contract": {
            "schema_version": "executor-goal-contract.v1",
            "north_star_ref": "north-star-1", "north_star_sha256": H,
            "task_spec_ref": "task-spec-1", "task_spec_sha256": H,
            "manifest_version": "manifest-v1", "manifest_sha256": lab.policy["manifest_sha256"],
            "approval_ref": "policy:" + lab.policy["policy_id"],
            "thread_id": "msg_thread123", "run_id": run,
            "acceptance_criteria": ["Canary tests pass"], "evidence_requirements": ["Verifiable methodology receipt"],
        },
    }


def authorized_dispatch(lab, monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1", "1")
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT", "1")
    monkeypatch.setattr(dispatch.executor, "ensure_account", lambda: None)
    monkeypatch.setattr(dispatch.executor, "isolation_enabled", lambda: True)
    monkeypatch.setattr(dispatch.infra, "inspect", lambda **kw: {"status": "PASS", "errors": []})
    monkeypatch.setattr(dispatch.rails, "is_paused", lambda _: False)


def test_native_no_playbook_graph_to_gate_to_merge(lab):
    cfg, sha = lab.run(1, GOOD, submit=False)
    completed(lab, "run-1", "run-1", sha)
    assert lab.tick()[0]["status"] == "SUBMITTED"
    assert lab.tick()[0]["status"] == "MERGED"
    assert lab.merged(sha)


def test_native_missing_roles_fails_closed(lab):
    cfg, sha = lab.run(1, GOOD, submit=False)
    completed(lab, "run-1", "run-1", sha, roles=False)
    assert lab.tick()[0]["code"] == "NO_METHODOLOGY_RECEIPT"
    assert lab.g.get_state(cfg).next == ("await_inner_loop",)


def test_protected_native_requires_independent_review(lab):
    cfg, sha = lab.run(1, GOOD, submit=False)
    lab.policy["tier"] = "protected"
    lab.sign(lab.policy)
    completed(lab, "run-1", "run-1", sha)
    assert lab.tick()[0]["status"] == "SUBMITTED"
    assert lab.tick()[0]["status"] == "NEEDS_INDEPENDENT_REVIEW"
    assert not lab.merged(sha)


def test_corrective_dispatch_budget_and_complete_recovery(lab, monkeypatch):
    cfg, sha = lab.run(1, GOOD, submit=False)
    completed(lab, "run-1", "run-1", sha, approval="owner-policy:wrong-format")
    assert lab.tick()[0]["code"] == "APPROVAL_REF_NOT_POLICY"
    authorized_dispatch(lab, monkeypatch)
    req = request(lab)
    assert dispatch.dispatch(lab.base, req, dry_run=True)["status"] == "PASS"
    assert attempts.used(lab.base, PID) == 0
    queued = dispatch.dispatch(lab.base, req, dry_run=False)
    assert queued["status"] == "ENQUEUED" and attempts.used(lab.base, PID) == 1
    assert jobstore.get(lab.base, queued["job_id"])["args"]["target"] == "run-1"
    assert dispatch.dispatch(lab.base, req, dry_run=False)["deduplicated"] is True
    changed = json.loads(json.dumps(req)); changed["task"] += " altered"
    with pytest.raises(dispatch.DispatchDenied, match="REPLAY_MISMATCH"):
        dispatch.check(lab.base, changed)
    completed(lab, "run-1-a1", "run-1", sha, bmad=True, job=jobstore.get(lab.base, queued["job_id"]))
    assert lab.tick()[0]["status"] == "SUBMITTED"
    assert lab.tick()[0]["status"] == "MERGED"
    assert lab.merged(sha)


def test_crash_between_reservation_and_enqueue_replays_exact_job(lab, monkeypatch):
    cfg, sha = lab.run(1, GOOD, submit=False)
    completed(lab, "run-1", "run-1", sha, approval="bad-reference")
    authorized_dispatch(lab, monkeypatch)
    req = request(lab)
    original = dispatch.executor.enqueue
    monkeypatch.setattr(dispatch.executor, "enqueue", lambda *a, **kw: (_ for _ in ()).throw(OSError("simulated crash")))
    with pytest.raises(OSError, match="simulated crash"):
        dispatch.dispatch(lab.base, req, dry_run=False)
    assert attempts.used(lab.base, PID) == 1
    monkeypatch.setattr(dispatch.executor, "enqueue", original)
    recovered = dm._recover_orphans(lab.base, original, authorized_projects={PID})
    assert len(recovered) == 1 and recovered[0]["status"] == "ORPHAN_RECOVERED"
    assert recovered[0]["run_id"] == "run-1-a1"
    assert not dm._recover_orphans(lab.base, original, authorized_projects={PID})
    assert attempts.used(lab.base, PID) == 1


def test_atomic_parallel_attempt_claim_and_budget(lab):
    def reserve(_):
        return attempts.reserve(lab.base, PID, "run-1-a1", 1,
                                {"target": "run-1", "template_job": "test", "note": "test"})
    with ThreadPoolExecutor(max_workers=8) as pool:
        answers = list(pool.map(reserve, range(8)))
    assert answers.count(True) == 1 and answers.count(False) == 7
    assert attempts.used(lab.base, PID) == 1
    with pytest.raises(attempts.AttemptDenied, match="BUDGET"):
        attempts.reserve(lab.base, PID, "run-1-a2", 1, {"target": "run-1", "note": "extra"})


def test_bad_playbook_and_approval_rejected_before_enqueue(lab, monkeypatch):
    lab.run(1, GOOD, submit=False)
    authorized_dispatch(lab, monkeypatch)
    req = request(lab, run="run-1", target="run-1")
    req.pop("target_run_id")
    req["playbooks"] = ["bmad-headless-code-review", "bmad-headless-code-review"]
    with pytest.raises(dispatch.DispatchDenied, match="MULTIPLE_PRIMARY"):
        dispatch.check(lab.base, req)
    req["playbooks"] = []
    req["goal_contract"]["approval_ref"] = "owner-policy:incorrect"
    with pytest.raises(dispatch.DispatchDenied, match="APPROVAL_REF_MISMATCH"):
        dispatch.check(lab.base, req)
    assert attempts.used(lab.base, PID) == 0


def test_mcp_identity_boundary_rejects_unauthorized_clients(monkeypatch):
    from mcp.server.auth.middleware import auth_context
    from outer_loop import mcp_roles
    from outer_loop.runtime_guardrails import RuntimeGuardViolation
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(auth_context, "get_access_token", lambda: None)
    with pytest.raises(RuntimeGuardViolation, match="STRICT_AUTH_REQUIRED"):
        mcp_roles.require_role("factory-builder")
    from types import SimpleNamespace
    monkeypatch.setattr(auth_context, "get_access_token",
                        lambda: SimpleNamespace(scopes=["factory-reader"], client_id="client-1"))
    with pytest.raises(RuntimeGuardViolation, match="STRICT_ROLE_REQUIRED"):
        mcp_roles.require_role("factory-builder")
    monkeypatch.setattr(auth_context, "get_access_token",
                        lambda: SimpleNamespace(scopes=["factory-builder"], client_id=""))
    with pytest.raises(RuntimeGuardViolation, match="STRICT_AUTH_REQUIRED"):
        mcp_roles.require_role("factory-builder")
    monkeypatch.setattr(auth_context, "get_access_token",
                        lambda: SimpleNamespace(scopes=["factory-builder"], client_id="client-2"))
    assert mcp_roles.require_role("factory-builder") == "client-2"


def test_orphan_replay_refuses_policy_rotation(lab, monkeypatch):
    cfg, sha = lab.run(1, GOOD, submit=False)
    completed(lab, "run-1", "run-1", sha, approval="bad-reference")
    authorized_dispatch(lab, monkeypatch)
    req = request(lab)
    original = dispatch.executor.enqueue
    monkeypatch.setattr(dispatch.executor, "enqueue", lambda *a, **kw: (_ for _ in ()).throw(OSError("crash")))
    with pytest.raises(OSError):
        dispatch.dispatch(lab.base, req, dry_run=False)
    monkeypatch.setattr(dispatch.executor, "enqueue", original)
    # A new genuine test-key signature changes authorization; old reservation
    # may not be replayed under the rotated policy hash.
    lab.policy["budget"]["max_repair_attempts"] = 2
    lab.policy["expires_at"] = lab.policy["expires_at"].replace("+00:00", "Z")
    lab.sign(lab.policy)
    out = dm._recover_orphans(lab.base, original, authorized_projects={PID})
    assert out[0]["code"] == "ATTEMPT_POLICY_CHANGED"
    assert attempts.used(lab.base, PID) == 1
