"""Deterministic guardrail checks. All checks are isolated; no device writes."""
import pytest
from outer_loop import runtime_guardrails as rg


def test_strict_blocks_legacy_model_runners(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    for program in ("opencode", "promptfoo"):
        with pytest.raises(rg.RuntimeGuardViolation):
            rg.reject_legacy_llm(program)
    with pytest.raises(rg.RuntimeGuardViolation):
        rg.reject_command(["/usr/local/bin/opencode", "run"])
    with pytest.raises(rg.RuntimeGuardViolation):
        rg.reject_command(["/usr/bin/promptfoo", "eval"])


def test_strict_rejects_unapproved_generic_commands(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    with pytest.raises(rg.RuntimeGuardViolation):
        rg.reject_command(["/usr/bin/python3", "-m", "pytest"])


@pytest.mark.parametrize("setting", ["observe", "strict", "broken", None])
def test_legacy_retired_in_every_runtime_mode(monkeypatch, setting):
    if setting is None:
        monkeypatch.delenv("OUTER_LOOP_RUNTIME_GUARDS", raising=False)
    else:
        monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", setting)
    for program in ("opencode", "promptfoo", "OpenCode", "PROMPTFOO"):
        with pytest.raises(rg.RuntimeGuardViolation, match="retired"):
            rg.reject_legacy_llm(program)


def test_unknown_mode_fails_closed(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "broken")
    with pytest.raises(rg.RuntimeGuardViolation):
        rg.reject_legacy_llm("opencode")


def test_strict_refuses_extension_worker_target(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    with pytest.raises(rg.RuntimeGuardViolation):
        rg.reject_unsafe_extra_target({"custom": "mypackage:run"}, "custom")
    rg.reject_unsafe_extra_target({"custom": "mypackage:run"}, "run_drive")


def valid_contract():
    return {
        "primary_method": "bmad",
        "selected_capabilities": ["factory-mcp", "bmad"],
        "method_evidence": {"method": "bmad", "status": "invoked", "evidence_ref": "tool-call:123"},
        "builder_actor": "builder-session",
        "stages": {
            "requirements": {"evidence_ref": "fies:requirements"},
            "implementation": {"evidence_ref": "fies:implementation"},
            "inner_verification": {"evidence_ref": "fies:tests"},
            "artifact_promotion": {"evidence_ref": "fies:promotion", "artifact_sha256": "a" * 64},
            "independent_outer_audit": {"evidence_ref": "fies:audit", "artifact_sha256": "a" * 64, "reviewer_actor": "auditor-session"},
            "fies_recording": {"evidence_ref": "fies:run"},
        },
    }


def test_receipt_requires_consistent_method_and_independent_audit():
    assert rg.check_workflow_contract(valid_contract())["ready"]
    invalid = valid_contract()
    invalid["selected_capabilities"].remove("bmad")
    assert not rg.check_workflow_contract(invalid)["ready"]
    invalid = valid_contract()
    invalid["stages"]["independent_outer_audit"]["artifact_sha256"] = "b" * 64
    assert not rg.check_workflow_contract(invalid)["ready"]
    invalid = valid_contract()
    invalid["stages"]["independent_outer_audit"]["reviewer_actor"] = "builder-session"
    assert not rg.check_workflow_contract(invalid)["ready"]
    invalid = valid_contract()
    invalid["stages"].pop("fies_recording")
    assert not rg.check_workflow_contract(invalid)["ready"]


def test_fallback_requires_explicit_reference():
    contract = valid_contract()
    contract["method_evidence"] = {"method": "bmad", "status": "approved_method_fallback"}
    assert not rg.check_workflow_contract(contract)["ready"]


def test_strict_builder_receipt_enforcement():
    sha = "a" * 40
    submission = {
        "commit_sha": sha, "inner_loop_gate_status": "passed",
        "builder_session_id": "claude-builder-1", "harness_used": "claude-code",
        "workflow_receipt": {
            "primary_method": "bmad",
            "selected_capabilities": ["factory-mcp", "bmad"],
            "method_status": "invoked",
            "client_invocation_ref": "verified-client:1",
            "preflight_evidence_ref": "probe:1",
        },
    }
    assert rg.validate_builder_submission(submission, expected_commit=sha) == []
    submission["harness_used"] = "opencode"
    assert rg.validate_builder_submission(submission, expected_commit=sha)
    submission["harness_used"] = "claude-code"
    submission["workflow_receipt"]["selected_capabilities"].append("matt-pocock-skills")
    assert rg.validate_builder_submission(submission, expected_commit=sha)
    submission["workflow_receipt"]["selected_capabilities"].pop()
    submission["workflow_receipt"]["method_status"] = "approved_method_fallback"
    assert rg.validate_builder_submission(submission, expected_commit=sha)
    submission["workflow_receipt"]["fallback_approval_ref"] = "approval:1"
    assert rg.validate_builder_submission(submission, expected_commit=sha) == []


def test_external_review_requires_exact_commit_independent_identity_and_full_findings():
    sha = "a" * 40
    criteria = [{"id": "c1"}, {"id": "c2"}]
    receipt = {
        "artifact_commit_sha": sha,
        "reviewer_actor": "Reviewer-2",
        "reviewer_session_id": "session:2",
        "review_evidence_ref": "fies:auditor-session-2",
        "findings": [
            {"acceptance_criterion_id": cid, "pass": True, "reason": "measured", "evidence_ref": "test:"+cid}
            for cid in ("c1", "c2")
        ],
    }
    assert rg.validate_external_review(receipt, expected_commit=sha, criteria=criteria, builder_actor="Builder-1") == []
    receipt["reviewer_actor"] = " BUILDER-1 "
    assert rg.validate_external_review(receipt, expected_commit=sha, criteria=criteria, builder_actor="Builder-1")
    receipt["reviewer_actor"] = "Reviewer-2"
    receipt["findings"].pop()
    assert rg.validate_external_review(receipt, expected_commit=sha, criteria=criteria, builder_actor="Builder-1")
    receipt["findings"].append({"acceptance_criterion_id": "c2", "pass": "yes", "reason": "x", "evidence_ref": "test"})
    assert rg.validate_external_review(receipt, expected_commit=sha, criteria=criteria, builder_actor="Builder-1")


def test_strict_refuses_generic_command_wrappers(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    for argv in (
        ["/usr/bin/env", "opencode", "run"],
        ["/bin/bash", "-lc", "opencode run"],
        ["/usr/bin/python3", "/tmp/wrapper.py"],
        ["/usr/bin/npx", "promptfoo", "eval"],
    ):
        with pytest.raises(rg.RuntimeGuardViolation):
            rg.reject_command(argv)


def test_workflow_contract_rejects_invalid_sha_and_duplicate_roadmaps():
    contract = valid_contract()
    contract["stages"]["artifact_promotion"]["artifact_sha256"] = "not-a-sha"
    contract["stages"]["independent_outer_audit"]["artifact_sha256"] = "not-a-sha"
    assert not rg.check_workflow_contract(contract)["ready"]
    contract = valid_contract()
    contract["selected_capabilities"].append("matt-pocock-skills")
    assert not rg.check_workflow_contract(contract)["ready"]


def test_pinned_strict_cannot_downgrade(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    with pytest.raises(rg.RuntimeGuardViolation):
        rg.require_pinned_mode("strict")
    rg.require_pinned_mode("observe")
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    rg.require_pinned_mode("strict")


def test_strict_routes_to_external_review_instead_of_promptfoo(monkeypatch):
    from outer_loop import nodes
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    assert nodes.route_after_precondition({"precondition_status": "passed"}) == "await_external_review"
    assert nodes.route_after_precondition({"precondition_status": "failed"}) == "escalate"
    assert nodes.route_after_evaluation({"evaluation_findings": [{"pass": False}]}) == "escalate"
    assert nodes.route_after_evaluation({"evaluation_findings": [{"pass": True}]}) == "promote"
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    assert nodes.route_after_precondition({"precondition_status": "passed", "evaluation_plan_enabled": True}) == "await_evaluation_plan"
    assert nodes.route_after_evaluation({"evaluation_findings": [{"pass": False}]}) == "translate_spec_delta"


def test_strict_forbids_shell_evaluation_before_subprocess(monkeypatch, tmp_path):
    from outer_loop import plan_executor

    def forbidden_spawn(*args, **kwargs):
        raise AssertionError("subprocess should not have been invoked")

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(plan_executor.subprocess, "run", forbidden_spawn)
    with pytest.raises(rg.RuntimeGuardViolation):
        plan_executor._run_script(
            {"id": "ac-1", "persona_id": "p"},
            {"method": "run-script", "script": "env bash -lc 'opencode run'"},
            tmp_path,
        )


def test_strict_forbids_openscience_llm_session_before_spawn(monkeypatch):
    from outer_loop import openscience_desktop

    def forbidden_spawn(*args, **kwargs):
        raise AssertionError("subprocess should not have been invoked")

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(openscience_desktop.subprocess, "run", forbidden_spawn)
    client = openscience_desktop.OpenScienceDesktopClient(executable="/usr/local/bin/osd")
    with pytest.raises(rg.RuntimeGuardViolation):
        client.send_and_wait("session-1", "Run an LLM on the AI device")


def test_fies_guard_requires_authenticated_receipt_fields():
    receipt = {
        "artifact_commit_sha": "a" * 40,
        "reviewer_actor": "reviewer",
        "reviewer_session_id": "reviewer",
        "review_evidence_ref": "fies:test",
        "findings": [{"acceptance_criterion_id": "c1", "pass": True, "reason": "verified", "evidence_ref": "test:1"}],
    }
    assert rg.validate_external_review(receipt, expected_commit="a" * 40,
                                      criteria=[{"id": "c1"}], builder_actor="builder") == []
    receipt["reviewer_session_id"] = "builder"
    assert rg.validate_external_review(receipt, expected_commit="a" * 40,
                                      criteria=[{"id": "c1"}], builder_actor="builder")
