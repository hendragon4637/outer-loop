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


def test_strict_keeps_deterministic_commands(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    rg.reject_command(["/usr/bin/python3", "-m", "pytest"])


def test_observe_preserves_historical_invocations(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    rg.reject_legacy_llm("opencode")
    rg.reject_legacy_llm("promptfoo")
    rg.reject_command(["/usr/bin/opencode", "run"])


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
