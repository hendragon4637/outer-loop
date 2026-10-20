"""
Write tiers for the policy store (Level 7 plan, Gate 2 item 4, adapted from
LifeOS): who may change what, enforced in code rather than in a prompt.

  Tier A  auto-overwrite   derived indexes (snapshots, retrieval caches)
  Tier B  logged append    history rows, use/agree counters
  Tier C  propose-only     lessons and policies -- a job may only *propose*
                           (status ``candidate``); only the benefit gate or a
                           human makes a candidate ``active``
  Tier D  untouchable      locked entries (anti-criteria), the north star and
                           the goldens' human labels -- only a human, and the
                           golden labels only through golden_labels.add_label

``check`` is the one function every policy mutation goes through
(policy_lifecycle.transition, dream.apply, entropy.sweep). Actors:

  human    the operator (CLI / MCP call made on the operator's say-so)
  gate     benefit_gate.decide (code, after a measured pass)
  dream    a dream operations list, after validation
  system   expiry and counter-driven retirement (code, no model)
"""
from __future__ import annotations

from typing import Any, Optional

ACTORS = ("human", "gate", "dream", "system")

TIER_A, TIER_B, TIER_C, TIER_D = "A", "B", "C", "D"


class TierViolation(PermissionError):
    """An actor tried a write its tier forbids. ``code`` is a stable reason."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def tier_of(entry: Optional[dict[str, Any]]) -> str:
    if entry is not None and entry.get("locked"):
        return TIER_D
    return TIER_C


# (actor, from_status, to_status) -> allowed for tier-C entries
_C_ALLOWED = {
    ("human", None, "candidate"), ("human", None, "active"),
    ("human", "candidate", "active"), ("human", "candidate", "rejected"), ("human", "active", "retired"),
    ("human", "retired", "active"), ("human", "candidate", "retired"),
    ("dream", None, "candidate"),
    ("gate", "candidate", "active"), ("gate", "candidate", "rejected"),
    ("system", "active", "retired"), ("system", "candidate", "rejected"), ("system", "candidate", "retired"),
}


def check(actor: str, *, frm: Optional[str], to: str, entry: Optional[dict[str, Any]] = None, op: str = "transition") -> None:
    """Raise TierViolation unless ``actor`` may move ``entry`` frm -> to."""
    if actor not in ACTORS:
        raise TierViolation("UNKNOWN_ACTOR", f"actor must be one of {ACTORS}, got {actor!r}")
    if tier_of(entry) == TIER_D and actor != "human":
        raise TierViolation("TIER_D_LOCKED", f"entry {entry.get('entry_id')!r} is locked (tier D): only a human may {op} it")
    if (actor, frm, to) not in _C_ALLOWED:
        raise TierViolation(
            "TIER_C_PROPOSE_ONLY" if to == "active" and actor == "dream" else "ILLEGAL_TRANSITION",
            f"{actor} may not move a lesson {frm or '(new)'} -> {to}",
        )
