"""Focused, provider-independent tests for goal readiness rules."""
from outer_loop.goals.models import (
    Goal, GoalVersion, Requirement, Severity, Uncertainty, assess_convergence,
)


def test_critical_open_uncertainty_blocks_readiness():
    spec = GoalVersion(
        version=1,
        north_star="Create a reliable research workflow",
        requirements=[Requirement("r1", "Reproducible results", ["Re-run from clean environment"])],
        uncertainties=[Uncertainty("u1", "Are human subjects involved?", Severity.CRITICAL)],
    )
    result = assess_convergence(spec)
    assert not result["ready"]
    assert "critical_uncertainty_open" in result["blockers"]


def test_resolved_critical_uncertainty_allows_readiness():
    spec = GoalVersion(
        version=2,
        north_star="Create a reliable research workflow",
        requirements=[Requirement("r1", "Reproducible results", ["Re-run from clean environment"])],
        uncertainties=[Uncertainty("u1", "Are human subjects involved?", Severity.CRITICAL, status="resolved", resolution="No")],
    )
    assert assess_convergence(spec)["ready"]


def test_requirement_without_acceptance_criteria_blocks_readiness():
    spec = GoalVersion(version=1, north_star="Build a product", requirements=[Requirement("r1", "It should be intuitive")])
    result = assess_convergence(spec)
    assert not result["ready"]
    assert result["requirements_missing_acceptance_criteria"] == ["r1"]


def test_goal_factory_creates_version_one():
    goal = Goal.create("Research factory", "Reproducible open research", "research-principal")
    assert goal.current_version.version == 1
    assert goal.current_version.north_star == "Reproducible open research"
