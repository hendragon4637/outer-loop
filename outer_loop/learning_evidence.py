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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .intelligence.store import FIESStore, LEARNING_STATUSES, canonical_json, sha256_text, utc_now

SCHEMA_VERSION = 1
MODES = frozenset({"disabled", "observe", "enabled"})
STATUSES = LEARNING_STATUSES
MODE_ENV = "OUTER_LOOP_REAL_PROJECT_LEARNING_MODE"
BUDGET_ENV = "OUTER_LOOP_REAL_PROJECT_LEARNING_BUDGET"
SHA_RE = re.compile(r"^[0-9a-f]{40,64}$")
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
RECEIPT_ID_RE = re.compile(r"^mr-[0-9a-f]{32}$")
SECRET_RE = re.compile(
    r"(?i)(authorization:|password\s*[:=]|token\s*[:=]|secret\s*[:=]|api[_-]?key\s*[:=]|bearer\s"
    r"|sk-[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{16}|-----BEGIN"
    r"|://[^/\s:@]+:[^/\s@]*@|eyJ[A-Za-z0-9_-]+\.)"
)
REF_BODY_RE = re.compile(r"[A-Za-z0-9._:/@#+=,-]+")
ALLOWED_REF_PREFIXES = ("artifact:", "fies:", "file:", "git:", "promotion:", "review:", "sha256:", "test:")
FINDING_REF_PREFIXES = ("review:", "sha256:", "artifact:", "file:")
_PATH_RE = re.compile(r"(?:^|(?<=[\s'\"(=:]))/\S*")

# Trusted code-owned policy. Project artifacts cannot supply or override it.
ELIGIBILITY_POLICY: dict[str, Any] = {
    "version": "real-project-learning-v2",
    "requires_verified_milestone": True,
    "requires_grounded_gap": True,
    "requires_positive_budget": True,
    "candidate_requires_independent_review": True,
    "budget_source": "trusted_environment_at_decision_time",
    "independent_findings_via": "authenticated factory-reviewer attach path",
    "allowed_gap_kinds": ["audit_finding", "measured_inefficiency", "recurring_failure", "verified_defect"],
    "production_playbook_promotion": "never",
}
POLICY_HASH = sha256_text(canonical_json(ELIGIBILITY_POLICY))


class EvidenceConflict(ValueError):
    """The same replay key was presented with different immutable evidence."""


def mode() -> str:
    value = os.environ.get(MODE_ENV, "disabled").strip().lower()
    if value not in MODES:
        raise ValueError("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE must be disabled, observe, or enabled")
    return value


def trusted_budget() -> int:
    """Experimental budget from trusted server configuration only (0..100, invalid -> 0)."""
    try:
        value = int(os.environ.get(BUDGET_ENV, "0").strip())
    except ValueError:
        return 0
    return max(0, min(value, 100))


def error_text(exc: BaseException) -> str:
    """Exception type plus a short message with absolute paths removed."""
    message = _PATH_RE.sub("<path>", str(exc))[:120]
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


def failure_result(exc: BaseException, *, type_only: bool = False) -> dict[str, Any]:
    raw = os.environ.get(MODE_ENV, "disabled").strip().lower()[:40]
    return {"mode": raw, "status": "recording_failed", "recorded": False,
            "error": type(exc).__name__ if type_only else error_text(exc)}


def _normalize_created_at(value: Any) -> str:
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text[-1] in "Zz":
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return utc_now()
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    return utc_now()


def _screen(value: str, field: str) -> str:
    if SECRET_RE.search(value):
        raise ValueError(f"{field} appears to contain secret material")
    return value


def _safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not SAFE_ID_RE.fullmatch(value):
        raise ValueError(f"{field} must be a safe 1-200 character identifier")
    return _screen(value, field)


def _sha(value: str | None, field: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not SHA_RE.fullmatch(value.lower()):
        raise ValueError(f"{field} must be a 40-64 character hexadecimal digest")
    return value.lower()


def _safe_ref(value: str, field: str, prefixes: tuple[str, ...] = ALLOWED_REF_PREFIXES) -> str:
    if not isinstance(value, str) or len(value) > 500 or "\n" in value or "\r" in value:
        raise ValueError(f"{field} must be a single-line reference of at most 500 characters")
    if SECRET_RE.search(value):
        raise ValueError(f"{field} appears to contain secret material")
    prefix = next((p for p in prefixes if value.startswith(p)), None)
    if prefix is None:
        raise ValueError(f"{field} must use an approved reference prefix")
    body = value[len(prefix):]
    if not body or not REF_BODY_RE.fullmatch(body):
        raise ValueError(f"{field} contains characters outside the safe reference set")
    if ".." in value or (prefix == "file:" and body.startswith("/")):
        raise ValueError(f"{field} must not contain path traversal or absolute paths")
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
            "summary": _screen(str(raw.get("summary", ""))[:300], f"grounded_findings[{i}].summary"),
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
    if isinstance(experiment_budget, bool) or not isinstance(experiment_budget, int) or experiment_budget < 0 or experiment_budget > 100:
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
        "created_at": _normalize_created_at(created_at),
    }
    key_material = {k: stable[k] for k in ("project_id", "source_kind", "source_id", "head_sha", "milestone_kind")}
    idempotency_key = sha256_text("milestone-v2:" + canonical_json(key_material))
    return {**stable, "receipt_id": "mr-" + idempotency_key[:32], "idempotency_key": idempotency_key}


def decide_eligibility(receipt: dict[str, Any], attached_findings: Iterable[dict[str, Any]] = (),
                       budget: int | None = None) -> dict[str, Any]:
    """Deterministic policy decision. The receipt's own experiment_budget is provenance
    only; the budget used is the trusted server budget at decision time."""
    used = trusted_budget() if budget is None else max(0, min(int(budget), 100))
    attached = sorted(attached_findings, key=lambda f: f["finding_id"])
    attached_ids = [f["finding_id"] for f in attached]
    findings_digest = sha256_text(canonical_json(attached_ids))
    own = receipt.get("grounded_findings") or []
    independent = [f for f in own if f.get("independently_attributed") is True]
    unattributed = [f for f in own if f.get("independently_attributed") is not True]
    gap_count = len(independent) + len(attached)
    reasons: list[str] = []
    status = "not_eligible"
    if receipt.get("verification") != "pass":
        reasons.append("milestone verification did not pass")
    elif receipt.get("base_sha") is None or not receipt.get("provenance_hashes"):
        status = "escalate"
        reasons.append("verified milestone has incomplete source provenance")
    elif gap_count == 0 and not unattributed:
        reasons.append("no grounded quality or efficiency gap")
    elif gap_count == 0:
        status = "awaiting_independent_review"
        reasons.append("grounded gap awaits independently authenticated review")
    elif used <= 0:
        reasons.append(f"trusted experimental budget is zero; {gap_count} independent grounded gap(s) recorded")
    else:
        status = "candidate_eligible"
        reasons.append("verified milestone has an independently attributed gap and positive trusted budget")
    replay_key = sha256_text(canonical_json({
        "receipt_id": receipt.get("receipt_id"), "head_sha": receipt.get("head_sha"), "policy_hash": POLICY_HASH,
        "findings_digest": findings_digest, "budget_used": used,
    }))
    return {
        "schema_version": SCHEMA_VERSION,
        "decision_id": "ld-" + replay_key[:32],
        "replay_key": replay_key,
        "receipt_id": receipt.get("receipt_id"),
        "status": status,
        "reason": "; ".join(reasons),
        "policy_version": ELIGIBILITY_POLICY["version"],
        "policy_hash": POLICY_HASH,
        "source_head_sha": receipt.get("head_sha"),
        "independent_gap_count": gap_count,
        "attached_finding_ids": attached_ids,
        "findings_digest": findings_digest,
        "budget_used": used,
        "handoff": {
            "quality_graph": "bounded interrupt/resume comparison; caller supplies agent results",
            "principal_evolution": "isolated candidate registry and paired comparison",
            "launch_authorized": False,
            "production_playbook_promotion": False,
        },
        "created_at": receipt.get("created_at"),
    }


def _conflict_aware(fn):
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            if "conflict" in str(exc).lower() and not isinstance(exc, EvidenceConflict):
                raise EvidenceConflict(str(exc)) from exc
            raise
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


@_conflict_aware
def record_receipt(base_dir: str | Path, receipt: dict[str, Any], *, selected_mode: str | None = None) -> dict[str, Any]:
    current = selected_mode or mode()
    if current not in MODES:
        raise ValueError("invalid learning mode")
    if current == "disabled":
        return {"mode": current, "status": "disabled", "recorded": False}
    stored_receipt, decision = FIESStore(base_dir).record_milestone_and_decision(receipt, decide_eligibility)
    return {
        "mode": current,
        "status": decision["status"],
        "recorded": True,
        "receipt_id": stored_receipt["receipt_id"],
        "decision_id": decision["decision_id"],
        "duplicate": bool(stored_receipt.get("duplicate")),
        "experiment_launch": "not_authorized",
    }


def safe_record(base_dir: str | Path, receipt: dict[str, Any]) -> dict[str, Any]:
    """Non-blocking delivery hook. Product promotion already happened."""
    try:
        return record_receipt(base_dir, receipt)
    except Exception as exc:
        return failure_result(exc)


def capture_if_enabled(base_dir: str | Path, **receipt_fields: Any) -> dict[str, Any] | None:
    """Delivery hook: None when disabled (fully inert); otherwise a contained result."""
    try:
        current = mode()
        if current == "disabled":
            return None
        return record_receipt(base_dir, build_receipt(**receipt_fields), selected_mode=current)
    except Exception as exc:
        return failure_result(exc)


def safe_capture(base_dir: str | Path, **receipt_fields: Any) -> dict[str, Any]:
    """Contain both receipt construction and persistence after delivery."""
    result = capture_if_enabled(base_dir, **receipt_fields)
    if result is None:
        return {"mode": "disabled", "status": "disabled", "recorded": False}
    return result


MAX_FINDINGS_PER_RECEIPT = 50


def attach_findings(base_dir: str | Path, *, receipt_id: str, reviewer_client_id: str,
                    reviewed_head_sha: str, findings: Any, selected_mode: str | None = None) -> dict[str, Any]:
    """Attach independently attributed findings to a verified receipt.

    ``reviewer_client_id`` MUST be supplied by the server from authentication, never
    from caller-controlled input. No experiment is launched and nothing is promoted."""
    current = selected_mode or mode()
    if current not in MODES:
        raise ValueError("invalid learning mode")
    if current == "disabled":
        return {"mode": current, "status": "disabled", "recorded": False}
    if not isinstance(reviewer_client_id, str) or not reviewer_client_id.strip():
        raise ValueError("reviewer_client_id must come from server authentication")
    reviewer = _safe_id(reviewer_client_id, "reviewer_client_id")
    if not isinstance(receipt_id, str) or not RECEIPT_ID_RE.fullmatch(receipt_id):
        raise ValueError("receipt_id is malformed")
    head = _sha(reviewed_head_sha, "reviewed_head_sha")
    if not isinstance(findings, (list, tuple)) or not 1 <= len(findings) <= 20:
        raise ValueError("findings must be a list of 1 to 20 items")
    now = utc_now()
    rows: list[dict[str, Any]] = []
    for i, raw in enumerate(findings):
        if not isinstance(raw, dict):
            raise ValueError(f"findings[{i}] must be an object")
        kind = raw.get("kind")
        if kind not in ELIGIBILITY_POLICY["allowed_gap_kinds"]:
            raise ValueError(f"findings[{i}].kind is not trusted by policy")
        ref = _safe_ref(raw.get("evidence_ref", ""), f"findings[{i}].evidence_ref", FINDING_REF_PREFIXES)
        summary = raw.get("summary", "")
        if not isinstance(summary, str) or len(summary) > 300:
            raise ValueError(f"findings[{i}].summary must be a string of at most 300 characters")
        _screen(summary, f"findings[{i}].summary")
        finding_id = "lf-" + sha256_text(canonical_json({
            "receipt_id": receipt_id, "reviewer_client_id": reviewer, "kind": kind, "evidence_ref": ref}))[:32]
        # Caller-supplied attribution/reviewer fields are intentionally dropped.
        rows.append({"finding_id": finding_id, "receipt_id": receipt_id, "reviewer_client_id": reviewer,
                     "kind": kind, "evidence_ref": ref, "summary": summary, "created_at": now})
    store = FIESStore(base_dir)
    receipt = store.get_milestone_receipt(receipt_id)
    if receipt is None:
        raise ValueError("unknown milestone receipt")
    if receipt.get("verification") != "pass":
        raise ValueError("findings can only be attached to a verified (pass) milestone")
    if receipt.get("head_sha") != head:
        raise ValueError("reviewed_head_sha does not match the receipt head_sha")
    existing_ids = {f["finding_id"] for f in store.list_learning_findings(receipt_id)}
    total = len(existing_ids | {r["finding_id"] for r in rows})
    if total > MAX_FINDINGS_PER_RECEIPT:
        raise ValueError(f"at most {MAX_FINDINGS_PER_RECEIPT} findings may be attached per receipt")
    try:
        results, decision = store.record_findings_and_decision(receipt_id, rows, decide_eligibility)
    except ValueError as exc:
        if "conflict" in str(exc).lower():
            raise EvidenceConflict(str(exc)) from exc
        raise
    return {
        "mode": current, "status": decision["status"], "recorded": True, "receipt_id": receipt_id,
        "decision_id": decision["decision_id"], "finding_ids": [r["finding_id"] for r in results],
        "duplicate": all(r["duplicate"] for r in results) and bool(decision.get("duplicate")),
        "experiment_launch": "not_authorized",
    }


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
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
        raise ValueError("limit must be an integer between 1 and 200")
    rows, next_cursor = FIESStore(base_dir).list_learning_candidates(status=status, limit=limit, cursor=cursor)
    return {"policy_version": ELIGIBILITY_POLICY["version"], "policy_hash": POLICY_HASH,
            "items": rows, "next_cursor": next_cursor, "read_only": True}
