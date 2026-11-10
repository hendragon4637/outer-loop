"""Versioned quality-evidence record (quality_evidence/v1) built from probe + fusion output.

SHADOW ONLY: pure functions, no I/O, no FIES writes, no graph wiring. Records are marked
status="experimental" and promotion="none" so they cannot be confused with accepted evidence.
"""
from __future__ import annotations

import hashlib
import json

from .evaluator_fusion import CLASSES, EVALUATOR_VERSION, classify, compare, task_answers

SCHEMA = "quality_evidence/v1"
REQUIRED = ("schema", "task_id", "run_id", "role", "artifact_sha256", "evaluator_version", "probe_version",
            "dataset_version", "capture_env", "classes", "task_answers", "status", "promotion", "idempotency_key")


def build(*, task_id: str, run_id: str, role: str, probe: dict, artifact_id: str, dataset_version: str, visual: dict | None = None) -> dict:
    """role: 'baseline' | 'candidate'. probe: parsed probe.json (the whole file)."""
    art = probe["artifacts"][artifact_id]
    cl = classify(art, visual)
    rec = {
        "schema": SCHEMA, "task_id": task_id, "run_id": run_id, "role": role,
        "artifact_sha256": art["sha256"], "evaluator_version": EVALUATOR_VERSION, "probe_version": probe["probe_version"],
        "dataset_version": dataset_version, "capture_env": {"node": probe.get("node"), "widths": sorted(art["views"], key=int)},
        "classes": {c: {"verdict": cl[c]["verdict"], "status": cl[c]["status"]} for c in CLASSES},
        "task_answers": task_answers(art), "status": "experimental", "promotion": "none",
    }
    rec["idempotency_key"] = hashlib.sha256(json.dumps([task_id, run_id, role, rec["artifact_sha256"], EVALUATOR_VERSION], sort_keys=True).encode()).hexdigest()
    return rec


def validate(rec: dict) -> list[str]:
    errs = [f"missing {k}" for k in REQUIRED if k not in rec]
    if rec.get("schema") != SCHEMA:
        errs.append("bad schema")
    if rec.get("status") != "experimental" or rec.get("promotion") != "none":
        errs.append("shadow records must be experimental with promotion none")
    return errs


def pair(baseline: dict, candidate: dict, probe: dict, base_art: str, cand_art: str) -> dict:
    """Pair verdict from two records' underlying probe data; refuses records for different tasks or without status experimental."""
    if baseline["task_id"] != candidate["task_id"] or baseline["role"] != "baseline" or candidate["role"] != "candidate":
        raise ValueError("pair needs baseline and candidate of the same task")
    r = compare(classify(probe["artifacts"][base_art]), classify(probe["artifacts"][cand_art]))
    return {"schema": SCHEMA + "/pair", "task_id": baseline["task_id"], "verdict": r["verdict"], "cleared": r["cleared"], "introduced": r["introduced"],
            "evaluator_version": EVALUATOR_VERSION, "status": "experimental", "promotion": "none"}
