"""Historical Promptfoo result compatibility; execution is permanently retired.

Existing FIES/evaluation artifacts may contain Promptfoo-shaped results.
The parser remains available for reading those records. No CLI, agent server,
credentials, temporary worktree configuration or subprocess is used here.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional


def run_promptfoo_eval(worktree_path: Path, env: Optional[dict[str, str]] = None) -> list[dict]:
    """Fail closed: the legacy on-device Promptfoo evaluator is retired."""
    from .runtime_guardrails import reject_legacy_llm
    reject_legacy_llm("promptfoo")
    raise RuntimeError("Retired Promptfoo evaluator is unavailable")


def _parse_promptfoo_output(raw: dict) -> list[dict]:
    """Best-effort parse of promptfoo's eval JSON output into our
    EvaluationFinding shape. promptfoo's exact result schema can shift
    between versions -- treat this as the one place to update if a
    version bump changes it, not something nodes.py should ever need to
    know about."""
    findings: list[dict] = []
    results = raw.get("results", {}).get("results", raw.get("results", []))
    for r in results:
        vars_ = r.get("vars", {})
        grading = (r.get("gradingResult") or {})
        component_results = grading.get("componentResults") or [grading]
        for comp in component_results:
            findings.append(
                {
                    "acceptance_criterion_id": vars_.get("criterion_id", "unknown"),
                    "persona_id": vars_.get("persona_id", "unknown"),
                    "grading_provider": r.get("provider", {}).get("id", "unknown"),
                    "pass": bool(comp.get("pass", False)),
                    "score": comp.get("score"),
                    "reason": comp.get("reason", ""),
                }
            )
    return findings
