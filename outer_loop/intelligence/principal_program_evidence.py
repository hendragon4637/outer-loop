"""Read-only adapter: evidence-quality assessments -> effective evidence status (contract v1, EVIDENCE_QUALITY_CONTRACT.md).

Consumes files written by someone else (PR #33, or any authorized reviewer). Writes nothing. A missing directory is a valid state:
every generation is then `unassessed`. Nothing here names a particular assessor.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import principal_evolution as pe

SCHEMA_PREFIX = "principal-evidence-quality/"
SCHEMA = SCHEMA_PREFIX + "1"
STATUSES = ("valid", "degraded", "invalidated")
POSITIVE = ("provisional", "experimental_champion")  # frozen verdicts that could count as improvement
HOLDS = ("unassessed", "unreadable", "degraded", "invalidated")  # effective statuses that stop a positive verdict counting


def _digest(rec: dict) -> str:
    body = {k: v for k, v in rec.items() if k != "sha256"}
    return pe.sha(json.dumps(body, sort_keys=True, separators=(",", ":")))


def _check(rec: Any, generation: str) -> str | None:
    """Return the reason a record is unreadable, or None."""
    if not isinstance(rec, dict):
        return "not an object"
    if rec.get("schema") != SCHEMA:
        return f"unsupported schema {rec.get('schema')!r}"
    if rec.get("generation") != generation:
        return "generation does not match its directory"
    if rec.get("status") not in STATUSES:
        return f"bad status {rec.get('status')!r}"
    if not isinstance(rec.get("assessment_id"), str) or rec.get("sha256") != _digest(rec):
        return "missing id or hash mismatch"
    if rec.get("counts_as_improvement") not in (True, False):
        return "counts_as_improvement must be a bool"
    if rec["status"] != "valid" and rec["counts_as_improvement"] is not False:
        return "non-valid assessment must set counts_as_improvement false"
    return None


def _view(generation: str, status: str, **kw) -> dict[str, Any]:
    return {"generation": generation, "status": status, "counts_as_improvement": False, "assessment_id": None, "sha256": None,
            "effective": None, "reason": None, "assessor": None, **kw}


def effective(evidence_dir: str | Path | None, generation: str) -> dict[str, Any]:
    """Effective evidence status of one generation. Never raises on bad input: bad input is `unreadable`, which counts for nothing."""
    d = Path(evidence_dir) / generation if evidence_dir else None
    if d is None or not d.is_dir():
        return _view(generation, "unassessed", reason="no assessment on file")
    recs: list[dict] = []
    for p in sorted(d.glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as ex:
            return _view(generation, "unreadable", reason=f"{p.name}: {type(ex).__name__}")
        bad = _check(rec, generation)
        if bad:
            return _view(generation, "unreadable", reason=f"{p.name}: {bad}")
        recs.append(rec)
    if not recs:
        return _view(generation, "unassessed", reason="no assessment on file")
    superseded = {r.get("supersedes") for r in recs if r.get("supersedes")}
    latest = [r for r in recs if r["assessment_id"] not in superseded]
    if len(latest) != 1:
        return _view(generation, "unreadable", reason=f"{len(latest)} latest assessments; a superseding record is needed")
    r = latest[0]
    return _view(generation, r["status"], counts_as_improvement=bool(r["counts_as_improvement"]) and r["status"] == "valid",
                 assessment_id=r["assessment_id"], sha256=r["sha256"], effective=r.get("effective"), assessor=r.get("assessor"),
                 reason="; ".join(f.get("description", "") for f in r.get("findings", []) if isinstance(f, dict))[:300] or None)


def counts_as_improvement(view: dict, frozen_verdict: str) -> bool:
    """A positive frozen verdict counts only on a `valid` assessment that says so. Other verdicts never count as improvement."""
    return frozen_verdict in POSITIVE and view["status"] == "valid" and bool(view.get("counts_as_improvement"))


def needs_assessment(view: dict, frozen_verdict: str) -> bool:
    """Positive verdicts without a usable valid assessment hold their domain's improvement lane."""
    return frozen_verdict in POSITIVE and view["status"] in ("unassessed", "unreadable")


def materially_defective(view: dict, frozen_verdict: str) -> bool:
    return frozen_verdict in POSITIVE and view["status"] in ("invalidated", "degraded")


def effective_signals(sig: dict, view: dict) -> dict:
    """Signals as the controller should read them. The frozen signals are copied, never edited."""
    out = dict(sig)
    out["evidence_status"] = view["status"]
    if sig.get("verdict") in POSITIVE and not counts_as_improvement(view, sig["verdict"]):
        out["verdict"] = "inconclusive"
        out["delta"] = (view.get("effective") or {}).get("delta", 0.0) if view["status"] in ("invalidated", "degraded") else 0.0
        out["tie"] = out["delta"] == 0 and not sig.get("regressions")
        out["independent"] = False
    return out
