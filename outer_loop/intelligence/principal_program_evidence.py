"""Read-only adapter: PR #33 evidence-quality overlay -> effective evidence status for the program controller.

Interface consumed: principal_evidence_quality.effective(evolution_dir, generation) (PR #33). If that module is absent, or fails, every
generation reads as `unassessed` / `unverifiable` and the controller still runs. Writes nothing. Names no particular assessor.

Status mapping (the controller's vocabulary on the left):
  unassessed  <- unassessed                no overlay on file: a positive verdict holds its domain lane
  reviewed    <- reviewed_informational    assessed, not excluded: the verdict may count; the original gates still apply
  disputed    <- disputed                  material defect: excluded from confirmation, evaluator repair first
  unverifiable<- unverifiable or anything unknown or an exception: fail closed, holds like unassessed
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import principal_evolution as pe

try:
    from . import principal_evidence_quality as _eq
except ImportError:  # PR #33 not installed: the controller degrades to "nothing is assessed"
    _eq = None

POSITIVE = ("provisional", "experimental_champion")  # frozen verdicts that could count as improvement
MAP = {"unassessed": "unassessed", "reviewed_informational": "reviewed", "disputed": "disputed", "unverifiable": "unverifiable"}


def _view(generation: str, status: str, **kw) -> dict[str, Any]:
    return {"generation": generation, "status": status, "counts_as_improvement": False, "assessment_id": None, "sha256": None,
            "effective": None, "reason": None, "assessor": None, **kw}


def _files(evo_dir: Path, generation: str) -> list[Path]:
    d = evo_dir / "evidence-quality" / generation
    return sorted(p for p in d.glob("*.json") if p.is_file() and not p.is_symlink()) if d.is_dir() and not d.is_symlink() else []


def effective(evo_dir: str | Path, generation: str) -> dict[str, Any]:
    """Effective evidence status of one generation. Never raises: any failure is `unverifiable`, which counts for nothing."""
    if _eq is None:
        return _view(generation, "unassessed", reason="evidence-quality module not installed")
    evo = Path(evo_dir)
    try:
        r = _eq.effective(evo, generation)
        status = MAP.get(r.get("status"), "unverifiable")
        files = _files(evo, generation)
        fam = None
        for p in files:  # optional provenance field; absent today is fine and reads as unknown
            try:
                fam = fam or json.loads(p.read_text(encoding="utf-8")).get("reviewer_model_family")
            except (OSError, ValueError):
                pass
        digest = pe.sha("".join(p.name + pe.sha(p.read_bytes()) for p in files)) if files else None
        return _view(generation, status, counts_as_improvement=status == "reviewed" and r.get("eligible_for_confirmation") is True,
                     assessment_id=",".join(a["id"] for a in r.get("assessments", [])) or None, sha256=digest,
                     effective={"verdict": "inconclusive", "delta": 0.0} if status == "disputed" else None, assessor={"model_family": fam} if fam else None,
                     reason="; ".join(r.get("blockers", []))[:300] or r.get("note"))
    except Exception as ex:  # noqa: BLE001 - the controller must not crash on an overlay it cannot read
        return _view(generation, "unverifiable", reason=f"{type(ex).__name__}: overlay could not be read")


def counts_as_improvement(view: dict, frozen_verdict: str) -> bool:
    """A positive frozen verdict counts only when the overlay reviewed it and did not exclude it. Other verdicts never count as improvement."""
    return frozen_verdict in POSITIVE and view["status"] == "reviewed" and bool(view.get("counts_as_improvement"))


def needs_assessment(view: dict, frozen_verdict: str) -> bool:
    """Positive verdicts with no usable assessment hold their domain's improvement lane."""
    return frozen_verdict in POSITIVE and view["status"] in ("unassessed", "unverifiable")


def materially_defective(view: dict, frozen_verdict: str) -> bool:
    return frozen_verdict in POSITIVE and view["status"] == "disputed"


def effective_signals(sig: dict, view: dict) -> dict:
    """Signals as the controller should read them. The frozen signals are copied, never edited."""
    out = dict(sig)
    out["evidence_status"] = view["status"]
    if sig.get("verdict") in POSITIVE and not counts_as_improvement(view, sig["verdict"]):
        out["verdict"] = "inconclusive"
        out["delta"] = (view.get("effective") or {}).get("delta", 0.0)
        out["tie"] = out["delta"] == 0 and not sig.get("regressions")
        out["independent"] = False
    return out
