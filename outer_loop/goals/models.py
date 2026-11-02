"""Portable goal specification and convergence checks.

This module is intentionally independent of LangGraph and provider SDKs so
specification quality can be tested deterministically before execution.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import json
import uuid


class Severity(str, Enum):
    CRITICAL = "critical"
    ACCEPTABLE = "acceptable"
    EXPLORATORY = "exploratory"


@dataclass(slots=True)
class Requirement:
    id: str
    statement: str
    acceptance_criteria: list[str] = field(default_factory=list)
    priority: str = "must"
    source: str = "user"


@dataclass(slots=True)
class QualityDimension:
    id: str
    name: str
    intent: str
    positive_examples: list[str] = field(default_factory=list)
    negative_examples: list[str] = field(default_factory=list)
    tradeoffs: list[str] = field(default_factory=list)
    evaluation_method: str = "expert_review"


@dataclass(slots=True)
class Assumption:
    id: str
    statement: str
    confidence: float
    impact: Severity = Severity.ACCEPTABLE
    reversible: bool = True
    validation_plan: str = ""

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("assumption confidence must be between 0 and 1")


@dataclass(slots=True)
class Uncertainty:
    id: str
    question: str
    severity: Severity = Severity.ACCEPTABLE
    resolution_route: str = "investigate"  # investigate | ask_user | prototype | accept
    status: str = "open"  # open | resolved | accepted
    resolution: str = ""


@dataclass(slots=True)
class Decision:
    id: str
    question: str
    choice: str
    rationale: str = ""
    decided_by: str = "user"
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass(slots=True)
class Evidence:
    id: str
    claim_or_requirement_id: str
    description: str
    source_uri: str = ""
    evidence_type: str = "reference"
    confidence: float = 0.8


@dataclass(slots=True)
class PreferenceExample:
    id: str
    context: str
    preferred: str
    rejected: str = ""
    reason: str = ""
    dimension_id: str = ""


@dataclass(slots=True)
class GoalVersion:
    version: int
    north_star: str
    requirements: list[Requirement] = field(default_factory=list)
    quality_dimensions: list[QualityDimension] = field(default_factory=list)
    assumptions: list[Assumption] = field(default_factory=list)
    uncertainties: list[Uncertainty] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    preference_examples: list[PreferenceExample] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass(slots=True)
class Goal:
    id: str
    title: str
    owner_principal_id: str
    current_version: GoalVersion
    status: str = "discovery"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @classmethod
    def create(cls, title: str, north_star: str, owner_principal_id: str) -> "Goal":
        return cls(str(uuid.uuid4()), title, owner_principal_id, GoalVersion(1, north_star))

    def to_json(self) -> str:
        return json.dumps(asdict(self), default=lambda x: x.value if isinstance(x, Enum) else x, indent=2)


def assess_convergence(version: GoalVersion) -> dict[str, Any]:
    """Return a transparent readiness assessment; does not auto-approve a goal.

    Critical open uncertainty blocks execution. Other gaps are reported as
    warnings, not hidden behind a single confidence score.
    """
    missing_criteria = [r.id for r in version.requirements if not r.acceptance_criteria]
    critical_open = [u.id for u in version.uncertainties
                     if u.severity == Severity.CRITICAL and u.status == "open"]
    ungrounded_quality = [q.id for q in version.quality_dimensions
                          if not (q.positive_examples or q.negative_examples or q.evaluation_method)]
    low_confidence_high_impact = [a.id for a in version.assumptions
                                  if a.impact == Severity.CRITICAL and a.confidence < 0.75]
    ask_user = [u.id for u in version.uncertainties
                if u.status == "open" and u.resolution_route == "ask_user"]
    blockers = []
    if not version.north_star.strip():
        blockers.append("north_star_missing")
    if critical_open:
        blockers.append("critical_uncertainty_open")
    if missing_criteria:
        blockers.append("must_requirements_without_acceptance_criteria")
    return {
        "ready": not blockers,
        "status": "ready_for_execution" if not blockers else "discovery_required",
        "blockers": blockers,
        "critical_open_uncertainties": critical_open,
        "requirements_missing_acceptance_criteria": missing_criteria,
        "high_impact_low_confidence_assumptions": low_confidence_high_impact,
        "unresolved_user_decisions": ask_user,
        "quality_dimensions_without_examples_or_method": ungrounded_quality,
        "coverage": {
            "requirements": len(version.requirements),
            "quality_dimensions": len(version.quality_dimensions),
            "assumptions": len(version.assumptions),
            "evidence_items": len(version.evidence),
            "preference_examples": len(version.preference_examples),
        },
        "note": "Readiness is not a guarantee of subjective fit; retain independent intent audit after promotion.",
    }
