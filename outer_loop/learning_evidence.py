"""Real-project milestone evidence and bounded learning eligibility.

This module is deliberately an adapter, not an orchestrator. It records a
verified delivery outcome in FIES, derives a deterministic eligibility
decision from trusted policy, and exposes references to existing experimental
machinery. It never calls a model, launches an agent, changes a playbook, or
blocks product delivery.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterable

from .intelligence.store import FIESStore, canonical_json, sha256_text, utc_now

SCHEMA_VERSION = 1
MODES = frozenset({"disabled", "observe", "enabled"})
STATUSES = frozenset({
    "not_eligible", "candidate_eligible", "escalate", "awaiting_independent_review",
})
SHA_RE = re.compile(r"^[0-9a-f]{40,64}$")
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
SECRET_RE = re.compile(r"(?i)(authorization:|password=|token=|api[_-]?key=|sk-[A-Za-z0-9]{12,})")
ALLOWED_REF_PREFIXES = ("artifact:", "fies:", "file:", "git:", "promotion:", "review:", "sha256:", "test:")

# Trusted code-owned policy. Project artifacts cannot supply or override it.
ELIGIBILITY_POLICY: dict[str, Any] = {
    "version": "real-project-learning-v1",
    "requires_verified_milestone": True,
    "requires_grounded_gap": True,
    "requires_positive_budget": True,
    "candidate_requires_independent_review": True,
    "allowed_gap_kinds": ["audit_finding", "measured_inefficiency", "recurring_failure", "verified_defect"],
    "production_playbook_promotion": "never",
}
POLICY_HASH = sha256_text(canonical_json(ELIGIBILITY_POLICY))


class EvidenceConflict(ValueError):
    """The same replay key was presented with different immutable evidence."""


def mode() -> str:
    value = os.environ.get("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "disabled").strip().lower()
    if value not in MODES:
        raise ValueError("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE must be disabled, observe, or enabled")
    return value


def _safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not SAFE_ID_RE.fullmatch(value):
        raise ValueError(f"{field} must be a safe 1-200 character identifier")
    return value


def _sha(value: str | None, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not SHA_RE.fullmatch(value.lower()):
        raise ValueError(f"{field} must be a 40-64 character hexadecimal digest")
    return value.lower()


def _safe_ref(value: str, field: str) -> str:
    if not isinstance(value, str) or len(value) > 500 or "\n" in value or "\r" in value:
        raise ValueError(f"{field} must be a single-line reference of at most 500 characters")
    if SECRET_RE.search(value):
        raise ValueError(f"{field} appears to contain secret material")
    if not value.startswith(ALLOWED_REF_PREFIXES):
        raise ValueError(f"{field} must use an approved reference prefix")
    return value


def _refs(values: Iterable[str] | None, field: str) -> list[str]:
    return [_safe_ref(v, field) for v in (values or [])]


def _grounded_findings(values: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for i, raw in enumerate(values or []):
        if not isinstance(raw, dict):
            raise ValueError(f"grounded_findings[{i}] must be an object")
        kind = raw.get("kind")
        if kind not in ELIGIBILITY_POLICY["allowed_gap_kinds"]:
            raise ValueError(f"grounded_findings[{i}].kind is not trusted by policy")
        result.append({
            "kind": kind,
            "evidence_ref": _safe_ref(raw.get("evidence_ref", ""), f"grounded_findings[{i}].evidence_ref"),
            "summary": str(raw.get("summary", ""))[:300],
            "source": _safe_id(str(raw.get("source", "unknown")), f"grounded_findings[{i}].source"),
            "independently_attributed": raw.get("independently_attributed") is True,
        })
    return result


def build_receipt(
    *,
    project_id: str,
    source_kind: str,
    source_id: str,
    milestone_kind: str,
    base_sha: str | None,
    head_sha: str,
    verification: str,
    independent_review: str = "not_run",
    task_spec_id: str | None = None,
    acceptance_criteria_ref: str | None = None,
    test_evidence_refs: Iterable[str] | None = None,
    screenshot_refs: Iterable[str] | None = None,
    telemetry_refs: Iterable[str] | None = None,
    evaluation_refs: Iterable[str] | None = None,
    provenance_hashes: dict[str, str] | None = None,
    test_outcomes: dict[str, int] | None = None,
    evaluator: dict[str, Any] | None = None,
    grounded_findings: Iterable[dict[str, Any]] | None = None,
    experiment_budget: int = 0,
    created_at: str | None = None,
) -> dict[str, Any]:
    if source_kind not in {"run", "promotion"}:
        raise ValueError("source_kind must be run or promotion")
    if verification not in {"pass", "fail", "unknown", "not_run"}:
        raise ValueError("invalid verification state")
    if independent_review not in {"verified", "pending", "not_run"}:
        raise ValueError("invalid independent_review state")
    if not isinstance(experiment_budget, int) or experiment_budget < 0 or experiment_budget > 100:
        raise ValueError("experiment_budget must be an integer between 0 and 100")
    outcomes = dict(test_outcomes or {})
    for outcome_name in ("passed", "failed", "skipped", "total"):
        count_value = outcomes.get(outcome_name, 0)
        if not isinstance(count_value, int) or count_value < 0:
            raise ValueError(f"test_outcomes.{outcome_name} must be a non-negative integer")
        outcomes[outcome_name] = count_value
    if outcomes["passed"] + outcomes["failed"] + outcomes["skipped"] != outcomes["total"]:
        raise ValueError("test outcome totals do not agree")
    hashes: dict[str, str] = {}
    for hash_name, hash_value in (provenance_hashes or {}).items():
        safe_name = _safe_id(str(hash_name), "provenance hash key")
        hashes[safe_name] = str(_sha(hash_value, f"provenance_hashes.{hash_name}"))
    reviewer = dict(evaluator or {})
    if reviewer:
        reviewer = {
            "identity": _safe_id(str(reviewer.get("identity", "unknown")), "evaluator.identity"),
            "independence": independent_review,
            "evidence_ref": _safe_ref(str(reviewer["evidence_ref"]), "evaluator.evidence_ref") if reviewer.get("evidence_ref") else None,
        }
    stable = {
        "schema_version": SCHEMA_VERSION,
        "project_id": _safe_id(project_id, "project_id"),
        "source_kind": source_kind,
        "source_id": _safe_id(source_id, "source_id"),
        "milestone_kind": _safe_id(milestone_kind, "milestone_kind"),
        "base_sha": _sha(base_sha, "base_sha", optional=True),
        "head_sha": _sha(head_sha, "head_sha"),
        "task_spec_id": _safe_id(task_spec_id, "task_spec_id") if task_spec_id else None,
        "acceptance_criteria_ref": _safe_ref(acceptance_criteria_ref, "acceptance_criteria_ref") if acceptance_criteria_ref else None,
        "test_evidence_refs": _refs(test_evidence_refs, "test_evidence_refs"),
        "screenshot_refs": _refs(screenshot_refs, "screenshot_refs"),
        "telemetry_refs": _refs(telemetry_refs, "telemetry_refs"),
        "evaluation_refs": _refs(evaluation_refs, "evaluation_refs"),
        "provenance_hashes": hashes,
        "verification": verification,
        "independent_review": independent_review,
        "test_outcomes": outcomes,
        "evaluator": reviewer or None,
        "grounded_findings": _grounded_findings(grounded_findings),
        "experiment_budget": experiment_budget,
        "created_at": created_at or utc_now(),
    }
    key_material = {k: stable[k] for k in ("project_id", "source_kind", "source_id", "head_sha")}
    idempotency_key = sha256_text("milestone-v1:" + canonical_json(key_material))
    return {**stable, "receipt_id": "mr-" + idempotency_key[:32], "idempotency_key": idempotency_key}


def decide_eligibility(receipt: dict[str, Any]) -> dict[str, Any]:
    reasons: list[str] = []
    status = "not_eligible"
    if receipt["verification"] != "pass":
        reasons.append("milestone verification did not pass")
    elif receipt["base_sha"] is None or not receipt["provenance_hashes"]:
        status = "escalate"
        reasons.append("verified milestone has incomplete source provenance")
    elif receipt["experiment_budget"] <= 0:
        reasons.append("trusted experimental budget is zero")
    elif not receipt["grounded_findings"]:
        reasons.append("no grounded quality or efficiency gap")
    elif receipt["independent_review"] != "verified" or not all(
        f["independently_attributed"] for f in receipt["grounded_findings"]
    ):
        status = "awaiting_independent_review"
        reasons.append("grounded gap awaits independently authenticated review")
    else:
        status = "candidate_eligible"
        reasons.append("verified milestone has an independently grounded gap and positive trusted budget")
    replay_key = sha256_text(canonical_json({
        "receipt_id": receipt["receipt_id"], "head_sha": receipt["head_sha"], "policy_hash": POLICY_HASH,
    }))
    return {
        "schema_version": SCHEMA_VERSION,
        "decision_id": "ld-" + replay_key[:32],
        "replay_key": replay_key,
        "receipt_id": receipt["receipt_id"],
        "status": status,
        "reason": "; ".join(reasons),
        "policy_version": ELIGIBILITY_POLICY["version"],
        "policy_hash": POLICY_HASH,
        "source_head_sha": receipt["head_sha"],
        "handoff": {
            "quality_graph": "bounded interrupt/resume comparison; caller supplies agent results",
            "principal_evolution": "isolated candidate registry and paired comparison",
            "launch_authorized": False,
            "production_playbook_promotion": False,
        },
        "created_at": receipt["created_at"],
    }


def record_receipt(base_dir: str | Path, receipt: dict[str, Any], *, selected_mode: str | None = None) -> dict[str, Any]:
    current = selected_mode or mode()
    if current not in MODES:
        raise ValueError("invalid learning mode")
    if current == "disabled":
        return {"mode": current, "status": "disabled", "recorded": False}
    store = FIESStore(base_dir)
    try:
        stored_receipt = store.record_milestone_receipt(receipt)
        decision = store.record_learning_decision(decide_eligibility(stored_receipt))
    except ValueError as exc:
        if "conflict" in str(exc).lower():
            raise EvidenceConflict(str(exc)) from exc
        raise
    return {
        "mode": current,
        "status": decision["status"],
        "recorded": True,
        "receipt_id": stored_receipt["receipt_id"],
        "decision_id": decision["decision_id"],
        "duplicate": bool(stored_receipt.get("duplicate") or decision.get("duplicate")),
        "experiment_launch": "not_authorized",
    }


def safe_record(base_dir: str | Path, receipt: dict[str, Any]) -> dict[str, Any]:
    """Non-blocking delivery hook. Product promotion already happened."""
    try:
        return record_receipt(base_dir, receipt)
    except Exception as exc:
        return {"mode": os.environ.get("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "disabled"),
                "status": "recording_failed", "recorded": False,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def safe_capture(base_dir: str | Path, **receipt_fields: Any) -> dict[str, Any]:
    """Contain both receipt construction and persistence after delivery."""
    try:
        current = mode()
        if current == "disabled":
            return {"mode": current, "status": "disabled", "recorded": False}
        return record_receipt(base_dir, build_receipt(**receipt_fields), selected_mode=current)
    except Exception as exc:
        return {"mode": os.environ.get("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "disabled"),
                "status": "recording_failed", "recorded": False,
                "error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def evidence_summary(receipt: dict[str, Any], decision: dict[str, Any], *, declared_total: int | None = None) -> dict[str, Any]:
    outcomes = receipt.get("test_outcomes") or {}
    actual = sum(int(outcomes.get(k, 0)) for k in ("passed", "failed", "skipped"))
    if actual != int(outcomes.get("total", -1)) or (declared_total is not None and actual != declared_total):
        raise ValueError("reported test totals diverge from underlying evidence")
    return {
        "receipt_id": receipt["receipt_id"], "decision_id": decision["decision_id"],
        "project_id": receipt["project_id"], "source_kind": receipt["source_kind"],
        "base_sha": receipt["base_sha"], "head_sha": receipt["head_sha"],
        "verification": receipt["verification"], "independent_review": receipt["independent_review"],
        "test_outcomes": outcomes, "evidence_refs": {
            "tests": receipt["test_evidence_refs"], "screenshots": receipt["screenshot_refs"],
            "telemetry": receipt["telemetry_refs"], "evaluations": receipt["evaluation_refs"],
        },
        "learning_status": decision["status"], "reason": decision["reason"],
        "experiment_launch": "not_authorized",
    }


def query_candidates(base_dir: str | Path, *, status: str | None = None, limit: int = 50,
                     cursor: str | None = None) -> dict[str, Any]:
    if status is not None and status not in STATUSES:
        raise ValueError("invalid learning status filter")
    if limit < 1 or limit > 200:
        raise ValueError("limit must be between 1 and 200")
    rows, next_cursor = FIESStore(base_dir).list_learning_candidates(status=status, limit=limit, cursor=cursor)
    return {"policy_version": ELIGIBILITY_POLICY["version"], "policy_hash": POLICY_HASH,
            "items": rows, "next_cursor": next_cursor, "read_only": True}
