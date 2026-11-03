"""Append-only evidence-quality overlay for recorded Principal experiments.

A quality assessment never rewrites frozen tests, scores, gates, or FIES history.
It can conservatively *disqualify* an experiment as evidence for confirmation
or promotion. This is not a substitute for an independently authored oracle.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from .principal_evolution import sha

GEN = re.compile(r"^gen-[0-9]{3,6}$")
ID = re.compile(r"^[a-z][a-z0-9_-]{2,79}$")
EFFECTS = {"exclude_improvement", "informational"}
SCHEMA_VERSION = "1"


def _checked_name(value: str, pattern: re.Pattern, label: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"unsafe {label}: {value!r}")
    return value


def assessment_directory(evolution_dir: str | Path, generation: str) -> Path:
    """Only versioned assessments beneath the explicitly supplied evolution root."""
    return Path(evolution_dir).resolve() / "evidence-quality" / _checked_name(generation, GEN, "generation")


def validate(assessment: dict, *, generation: str, result: dict | None = None) -> dict:
    """Validate a research assertion; never silently repair a malformed assessment."""
    if not isinstance(assessment, dict) or assessment.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported assessment schema")
    _checked_name(assessment.get("id"), ID, "assessment id")
    if assessment.get("generation") != _checked_name(generation, GEN, "generation"):
        raise ValueError("assessment targets a different generation")
    if assessment.get("effect") not in EFFECTS:
        raise ValueError("unknown evidence-quality effect")
    if not isinstance(assessment.get("reason"), str) or len(assessment["reason"].strip()) < 20:
        raise ValueError("assessment must document a specific reason")
    if not isinstance(assessment.get("recorded_by"), str) or not assessment["recorded_by"].strip():
        raise ValueError("assessment requires provenance")
    if not isinstance(assessment.get("source_refs"), list) or not assessment["source_refs"] or not all(
        isinstance(x, str) and x.strip() for x in assessment["source_refs"]
    ):
        raise ValueError("assessment requires source references")
    if not isinstance(assessment.get("affected_checks"), list) or not all(
        isinstance(x, dict) and isinstance(x.get("scenario_id"), str) and
        isinstance(x.get("check_group"), str) and x["scenario_id"] and x["check_group"]
        for x in assessment["affected_checks"]
    ):
        raise ValueError("affected_checks must identify scenario and group")
    if assessment["effect"] == "exclude_improvement" and not assessment["affected_checks"]:
        raise ValueError("exclusion needs an identified affected check")
    frozen = assessment.get("frozen_sha256")
    if not isinstance(frozen, str) or not re.fullmatch(r"[a-f0-9]{64}", frozen):
        raise ValueError("assessment must bind to a frozen criteria hash")
    if result is not None:
        if result.get("frozen_sha256") != frozen:
            raise ValueError("assessment does not match this generation's frozen criteria")
        cases = {(c["scenario_id"], k) for c in result.get("cases", []) for k in c.get("checks", {})}
        for check in assessment["affected_checks"]:
            if (check["scenario_id"], check["check_group"]) not in cases:
                raise ValueError("assessment refers to a non-existent graded check")
    return assessment


def append(evolution_dir: str | Path, assessment: dict) -> Path:
    """Create a new immutable assessment. Never overwrite or supersede in place.

    Reviewers can add a later informational finding, but any exclusion continues
    blocking automatic promotion until a separately governed correction process exists.
    """
    generation = _checked_name(assessment.get("generation"), GEN, "generation")
    root = Path(evolution_dir).resolve()
    result_path = root / generation / "results.json"
    result = json.loads(result_path.read_text(encoding="utf-8"))
    validate(assessment, generation=generation, result=result)
    directory = assessment_directory(root, generation)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (assessment["id"] + ".json")
    payload = json.dumps(assessment, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    # Publish via hard link: atomic create-if-absent, even under competing writers.
    fd, temporary = tempfile.mkstemp(prefix=".assessment-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        os.link(temporary, target)  # FileExistsError prevents replacement.
    finally:
        Path(temporary).unlink(missing_ok=True)
    return target


def effective(evolution_dir: str | Path, generation: str) -> dict:
    """Fail closed for malformed/mismatched assessments; otherwise preserve legacy generations.

    'unassessed' means no later quality review, NOT that the original tests are valid.
    A positive result still requires the original frozen gates and independent scrutiny.
    """
    if not isinstance(generation, str) or not GEN.fullmatch(generation):
        # No assessment directory can exist for this id, so there is no overlay (legacy and test ids). append() stays strict.
        return {"status": "unassessed", "eligible_for_confirmation": True, "blockers": [],
                "assessments": [], "note": "No quality overlay; original gates still apply"}
    root = Path(evolution_dir).resolve()
    directory = assessment_directory(root, generation)
    if not directory.exists():
        return {"status": "unassessed", "eligible_for_confirmation": True, "blockers": [],
                "assessments": [], "note": "No quality overlay; original gates still apply"}
    try:
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError("invalid assessment directory")
        result = json.loads((root / generation / "results.json").read_text(encoding="utf-8"))
        names = sorted(directory.iterdir())
        if any(p.is_symlink() or not p.is_file() or p.suffix != ".json" for p in names):
            raise ValueError("unexpected file in assessment directory")
        findings = []
        for p in names:
            item = json.loads(p.read_text(encoding="utf-8"))
            validate(item, generation=generation, result=result)
            if p.stem != item["id"]:
                raise ValueError("assessment filename differs from id")
            findings.append(item)
        if not findings:
            raise ValueError("empty assessment directory")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        return {"status": "unverifiable", "eligible_for_confirmation": False,
                "blockers": ["evidence-quality assessment cannot be verified: " + type(exc).__name__],
                "assessments": [], "note": "Fail closed; original frozen record remains unchanged"}
    excluded = [f for f in findings if f["effect"] == "exclude_improvement"]
    return {"status": "disputed" if excluded else "reviewed_informational",
            "eligible_for_confirmation": not excluded,
            "blockers": ["material evidence defect: " + f["id"] for f in excluded],
            "assessments": [{"id": f["id"], "effect": f["effect"], "reason": f["reason"],
                              "affected_checks": f["affected_checks"], "source_refs": f["source_refs"]}
                             for f in findings],
            "note": "Historical verdict and delta retained; quality finding is a separate research assessment"}
