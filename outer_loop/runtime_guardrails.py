"""Opt-in runtime execution guardrails for the existing factory.

OUTER_LOOP_RUNTIME_GUARDS=strict blocks legacy Ubuntu LLM launch paths.
Default 'observe' retains compatibility with historically sealed harness
scenarios. In strict mode the known OpenCode and Promptfoo launch points are
blocked BEFORE binary discovery or subprocess creation.

This module is not an OS sandbox: arbitrary shell MCPs, Python wrappers and
external Claude client tools remain outside this guard. Control those at their
own permission boundaries. Do not confuse attested workflow evidence with an
independent proof that a Claude Skill was genuinely invoked.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

MODES = frozenset({"observe", "strict"})
PRIMARY = frozenset({"bmad", "matt-pocock-skills"})
BLOCKED_PROGRAMS = frozenset({"opencode", "promptfoo"})
REQUIRED_STAGES = (
    "requirements", "implementation", "inner_verification",
    "artifact_promotion", "independent_outer_audit", "fies_recording",
)


class RuntimeGuardViolation(PermissionError):
    """A deterministic execution or workflow gate was not satisfied."""


def mode() -> str:
    value = os.environ.get("OUTER_LOOP_RUNTIME_GUARDS", "observe").strip().lower()
    if value not in MODES:
        raise RuntimeGuardViolation(
            "OUTER_LOOP_RUNTIME_GUARDS must be 'observe' or 'strict'; refusing unknown mode"
        )
    return value


def reject_legacy_llm(program: str) -> None:
    """Prevent the two known Ubuntu model-execution paths in strict mode."""
    if mode() == "strict" and program in BLOCKED_PROGRAMS:
        raise RuntimeGuardViolation(
            f"Legacy Ubuntu {program} execution is disabled in strict mode. "
            "Use a verified approved Claude client and an evidence-backed handoff."
        )


def reject_command(argv: list[str]) -> None:
    """Check the direct command executable; NOT a general command sandbox."""
    if mode() != "strict":
        return
    if not argv or not isinstance(argv[0], str):
        raise RuntimeGuardViolation("Executable argv is required")
    name = Path(argv[0]).name.lower()
    if name in BLOCKED_PROGRAMS or name in {"opencode.exe", "promptfoo.cmd"}:
        raise RuntimeGuardViolation(f"Legacy Ubuntu executable {name} is forbidden in strict mode")


def reject_unsafe_extra_target(extra: dict[str, str], tool: str) -> None:
    """Disallow runtime-pluggable arbitrary worker entrypoints under strict mode."""
    if mode() == "strict" and tool in extra:
        raise RuntimeGuardViolation(
            "OUTER_LOOP_WORKER_EXTRA_TARGETS is disabled in strict mode: "
            "unreviewed worker entrypoints cannot run"
        )


def check_workflow_contract(contract: dict[str, Any]) -> dict[str, Any]:
    """Validate a claimed workflow receipt; do not authenticate its producer.

    Intended for a prospective stage gate or a Claude Desktop dry-run probe.
    Required stages must have an evidence reference, artifact promotion and
    independent audit must refer to the SAME content hash, and the audit must
    identify a different actor from the builder. These are self-reported
    references until verified by authoritative FIES and promotion records.
    """
    issues: list[str] = []
    if not isinstance(contract, dict):
        return {"ready": False, "errors": ["contract must be an object"]}
    method = contract.get("primary_method")
    if method not in PRIMARY:
        issues.append("exactly one supported primary_method is required")
    selected = contract.get("selected_capabilities")
    if not isinstance(selected, list) or not selected or any(not isinstance(x, str) for x in selected):
        issues.append("selected_capabilities must be a nonempty list of ids")
    elif len(set(selected)) != len(selected):
        issues.append("duplicate selected capability")
    elif method in PRIMARY and method not in selected:
        issues.append("primary method must be selected")
    receipt = contract.get("method_evidence")
    if not isinstance(receipt, dict) or receipt.get("method") != method:
        issues.append("method evidence must identify the selected primary method")
    elif receipt.get("status") not in {"invoked", "approved_method_fallback"} or not receipt.get("evidence_ref"):
        issues.append("method evidence needs status and evidence_ref")
    stages = contract.get("stages")
    if not isinstance(stages, dict):
        issues.append("stages must be an object")
        stages = {}
    for stage in REQUIRED_STAGES:
        evidence = stages.get(stage)
        if not isinstance(evidence, dict) or not isinstance(evidence.get("evidence_ref"), str) or not evidence["evidence_ref"].strip():
            issues.append(f"{stage}: evidence_ref required")
    promoted = stages.get("artifact_promotion") if isinstance(stages.get("artifact_promotion"), dict) else {}
    audit = stages.get("independent_outer_audit") if isinstance(stages.get("independent_outer_audit"), dict) else {}
    if not promoted.get("artifact_sha256") or promoted.get("artifact_sha256") != audit.get("artifact_sha256"):
        issues.append("audit must reference the exact promoted artifact hash")
    if not contract.get("builder_actor") or not audit.get("reviewer_actor") or contract.get("builder_actor") == audit.get("reviewer_actor"):
        issues.append("audit reviewer must differ from builder actor")
    return {
        "ready": not issues,
        "errors": issues,
        "warning": "Receipt structure only: independently authenticate invocation and FIES refs at the enforced state transition.",
    }


def validate_external_review(
    receipt: dict[str, Any], *, expected_commit: str,
    criteria: list[dict[str, Any]], builder_actor: str
) -> list[str]:
    """Fail closed on missing/contradictory external reviewer attestations.

    Provenance is *claimed*, not authenticated. This rejects accidental
    skipping and malformed evidence but does not independently establish
    the identity of a remote Claude session.
    """
    import re
    errors: list[str] = []
    if not isinstance(receipt, dict):
        return ["external review receipt must be an object"]
    if not isinstance(expected_commit, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", expected_commit):
        errors.append("expected artifact commit must be a valid Git SHA-1")
    if receipt.get("artifact_commit_sha") != expected_commit:
        errors.append("review must target the submitted artifact commit")
    reviewer = receipt.get("reviewer_actor")
    if not isinstance(reviewer, str) or not reviewer.strip():
        errors.append("reviewer_actor required")
    elif reviewer.strip().casefold() == str(builder_actor).strip().casefold():
        errors.append("reviewer must differ from the builder")
    for key in ("reviewer_session_id", "review_evidence_ref"):
        if not isinstance(receipt.get(key), str) or not receipt[key].strip():
            errors.append(f"{key} required")
    findings = receipt.get("findings")
    if not isinstance(findings, list):
        return errors + ["findings must be a list"]
    expected = {c["id"] for c in criteria}
    ids = [f.get("acceptance_criterion_id") for f in findings if isinstance(f, dict)]
    if len(ids) != len(findings) or len(ids) != len(set(ids)) or set(ids) != expected:
        errors.append("findings must contain exactly one entry per frozen acceptance criterion")
    for f in findings:
        if not isinstance(f, dict):
            continue
        cid = f.get("acceptance_criterion_id")
        if type(f.get("pass")) is not bool:
            errors.append(f"{cid}: pass must be boolean")
        for key in ("reason", "evidence_ref"):
            if not isinstance(f.get(key), str) or not f[key].strip():
                errors.append(f"{cid}: {key} required")
    return errors
