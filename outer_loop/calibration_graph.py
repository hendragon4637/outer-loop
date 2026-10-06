"""
The calibration cycle runs on its own cadence (a batch size or time
window, whichever comes first) against data already sitting in the
database -- it doesn't pause waiting on an inner-loop harness, so it
doesn't need interrupt() the way the main graph does. Kept as a single
function rather than a multi-node graph for that reason.

v1 -> v2: reads evaluation_findings (the collapsed per-criterion shape)
instead of simulation_scores, and can now set triggers_new_run -- the
caller is responsible for actually starting that new run (graph.start_run
with the next run_number) when it sees that flag; this function itself
never touches git.

Its one hard rule, unchanged: a calibration cycle only ever proposes a
*new*, forward-referencing persona version. It never proposes reverting
to an earlier one -- "insufficient_data" is the correct output for a
noisy batch, not a rollback.

kappa, additive alongside the LLM-judged agreement_score (see kappa.py's
own module docstring for why both, not one replacing the other): a
purely mechanical companion statistic, computed independently of the
LLM call above and of this function's own min_batch_size gate --
_paired_kappa_labels below has its own, separate, fail-closed floor for
"is there anything real to compute this from" (see its docstring), so
kappa is reported (possibly None) on both the "completed" and
"insufficient_data" return paths rather than only the former.

state.Observation's `evidence` field is deliberately freeform (see its
own docstring) -- most observations logged today carry no structured,
per-criterion verdict at all, just a human's prose summary. kappa needs
a paired *categorical* label per item, not prose, so this only pairs an
observation in when its own evidence dict explicitly carries both
`acceptance_criterion_id` (str) and `criterion_verdict` (bool) keys --
an opt-in convention, not a new required field on Observation itself,
and not inferred from summary text. An observation without both keys
simply never contributes a pair; this is the same fail-closed discipline
golden.py's `_ELIGIBLE_ESCALATION_REASONS` already uses elsewhere in
this codebase (an explicit allowlist/shape check, never a best-effort
guess) -- see _paired_kappa_labels's own docstring.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from . import prompts
from .kappa import cohens_kappa
from .llm import call_json, get_llm


def _paired_kappa_labels(
    real_observations: list[dict[str, Any]], evaluation_findings: list[dict[str, Any]]
) -> list[tuple[bool, bool]]:
    """Builds (real_verdict, evaluation_verdict) pairs for cohens_kappa,
    joined on acceptance_criterion_id -- see module docstring for the
    explicit, fail-closed convention an Observation's `evidence` dict
    must follow to contribute a pair at all. `evaluation_findings` is
    this calibration cycle's one run's own findings at promotion time
    (see CALIBRATION_ANALYST's prompt framing above) -- at most one
    verdict per criterion, by nodes.evaluate's own contract, so
    last-one-wins on a duplicate acceptance_criterion_id is a non-issue
    in practice, not a real ambiguity being silently resolved."""
    finding_verdict_by_criterion = {
        f["acceptance_criterion_id"]: bool(f["pass"])
        for f in evaluation_findings
        if "acceptance_criterion_id" in f and "pass" in f
    }
    pairs: list[tuple[bool, bool]] = []
    for obs in real_observations:
        evidence = obs.get("evidence") or {}
        cid = evidence.get("acceptance_criterion_id")
        verdict = evidence.get("criterion_verdict")
        if not isinstance(cid, str) or not isinstance(verdict, bool):
            continue  # no explicit, structured label here -- skipped, never guessed at
        finding_verdict = finding_verdict_by_criterion.get(cid)
        if finding_verdict is None:
            continue  # nothing on this run's own findings to pair this observation's criterion against
        pairs.append((verdict, finding_verdict))
    return pairs


def run_calibration_cycle(
    *,
    project_id: str,
    real_observations: list[dict[str, Any]],
    evaluation_findings: list[dict[str, Any]],
    current_persona: dict[str, Any],
    min_batch_size: int = 8,
    langfuse_callbacks: Optional[list] = None,
) -> dict[str, Any]:
    """Returns:
        status: "completed" | "insufficient_data"
        agreement_score: float | None  -- the LLM analyst's own semantic read
        kappa: float | None  -- mechanical companion statistic; see module docstring
        findings: str | None
        triggers_new_run: bool
        new_persona: dict | None  -- set when a revision is proposed
    """
    kappa = cohens_kappa(_paired_kappa_labels(real_observations, evaluation_findings))

    if len(real_observations) < min_batch_size:
        return {
            "status": "insufficient_data",
            "agreement_score": None,
            "kappa": kappa,
            "findings": (
                f"Only {len(real_observations)} real observations since last cycle; "
                f"need at least {min_batch_size} to compare meaningfully."
            ),
            "triggers_new_run": False,
            "new_persona": None,
        }

    llm = get_llm(callbacks=langfuse_callbacks or [])
    parsed = call_json(
        llm,
        prompts.CALIBRATION_ANALYST.format(
            real_observations_json=real_observations,
            evaluation_findings_json=evaluation_findings,
        ),
    )

    new_persona = None
    if parsed.get("revised_persona"):
        new_persona = {
            **current_persona,
            "id": f"persona-{uuid.uuid4().hex[:10]}",
            "version_number": current_persona.get("version_number", 1) + 1,
            **parsed["revised_persona"],
            "superseded_from": current_persona.get("id"),
        }

    return {
        "status": parsed.get("status", "insufficient_data"),
        "agreement_score": parsed.get("agreement_score"),
        "kappa": kappa,
        "findings": parsed.get("findings"),
        "triggers_new_run": bool(parsed.get("triggers_new_run", False)),
        "new_persona": new_persona,
    }
