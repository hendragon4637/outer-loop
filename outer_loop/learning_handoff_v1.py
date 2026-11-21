"""Read-only, evidence-bound proposals from FIES learning candidates.

This does not run an agent, write a playbook, establish owner consent,
create a task, launch an experiment, or certify independent review.
Input rows MUST come from the factory's trusted FIES candidate query;
syntactic validation alone does not authenticate evidence or a human.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from . import learning_evidence

SCHEMA = "learning-playbook-handoff.v1"
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_SHA = re.compile(r"^[a-f0-9]{40,64}$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")


def _id(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{field} must be a bounded reference")
    return value


def _hash(value: Any, field: str, *, full: bool = False) -> str:
    if not isinstance(value, str) or not (_SHA256 if full else _SHA).fullmatch(value):
        raise ValueError(f"{field} must be a source hash")
    return value


def propose(row: dict[str, Any]) -> dict[str, Any]:
    """A deterministic experiment *proposal*, never execution authorization."""
    if not isinstance(row, dict):
        raise ValueError("candidate row is required")
    if row.get("status") != "candidate_eligible" or row.get("verification") != "pass":
        raise ValueError("only policy-eligible verified milestones may be proposed")
    handoff = row.get("handoff")
    if not isinstance(handoff, dict) or handoff.get("launch_authorized") is not False or handoff.get("production_playbook_promotion") is not False:
        raise ValueError("eligibility must not carry implicit launch/promotion authority")
    gap_count = row.get("independent_gap_count")
    if isinstance(gap_count, bool) or not isinstance(gap_count, int) or gap_count <= 0:
        raise ValueError("eligible candidate must record at least one independent gap")
    receipt_id = _id(row.get("receipt_id"), "receipt_id")
    decision_id = _id(row.get("decision_id"), "decision_id")
    project_id = _id(row.get("project_id"), "project_id")
    base = _hash(row.get("base_sha"), "base_sha")
    head = _hash(row.get("head_sha"), "head_sha")
    policy_hash = _hash(row.get("policy_hash"), "policy_hash", full=True)
    # Never emit raw finding summaries in the plan; they can contain
    # untrusted text. Only bounded immutable identifiers are carried over.
    findings = row.get("findings") or []
    if not isinstance(findings, list) or len(findings) > 50:
        raise ValueError("bad findings list")
    finding_ids = sorted({_id(f.get("finding_id"), "finding_id")
                          for f in findings if isinstance(f, dict)})
    key = {"receipt_id": receipt_id, "decision_id": decision_id,
           "policy_hash": policy_hash, "head_sha": head}
    proposal_hash = hashlib.sha256(json.dumps(key, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "schema_version": SCHEMA,
        "proposal_id": "lh-" + proposal_hash[:32],
        "source": {**key, "project_id": project_id, "base_sha": base,
                   "finding_ids": finding_ids, "independent_gap_count": gap_count},
        "experiment": {
            "mode": "proposal_only",
            "workspace": "new isolated experimental worktree, NOT production",
            "baseline": "existing frozen playbook at pinned version",
            "candidate": "one bounded additive playbook correction grounded in source evidence",
            "tests": "same frozen acceptance cases, with held-out cases and negative controls",
            "comparison": "equal budget and conditions, paired tests, quality and cost deltas",
            "handoff_targets": ["quality_graph", "principal_evolution"],
            "requires": ["Principal selects candidate", "owner authorizes experiment",
                         "frozen experimental dataset", "test evidence and hashes",
                         "separate external review before any promotion"],
        },
        "launch_authorized": False,
        "playbook_write_authorized": False,
        "independent_review_proven_by_plan": False,
        "production_promotion_authorized": False,
    }


def list_proposals(base_dir: str | Path, *, limit: int = 20,
                   cursor: str | None = None) -> dict[str, Any]:
    """Read-only projection of FIES' NEWEST verified policy decisions."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ValueError("limit must be 1..50")
    data = learning_evidence.query_candidates(
        base_dir, status="candidate_eligible", limit=limit, cursor=cursor)
    policy = data["policy_hash"]
    result = []
    for row in data["items"]:
        if row.get("policy_hash") != policy:
            raise ValueError("learning candidate policy mismatch")
        result.append(propose(row))
    return {"schema_version": SCHEMA, "policy_hash": policy,
            "items": result, "next_cursor": data["next_cursor"],
            "read_only": True, "experiment_launch": "not_authorized",
            "production_playbook_promotion": "not_authorized"}
