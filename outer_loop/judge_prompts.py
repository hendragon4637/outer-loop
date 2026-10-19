"""
Versioned judge prompts (Level 7 plan, Gate 1): the text the judge session
is told to follow lives in git, with history, hashes, and a record of
edits that were tried and rejected -- instead of inside a scheduled-task
prompt where it can drift unseen.

Layout, in the reserved ``_policy`` project (policy_repo.py)::

    .outer_loop/judge/<name>/v1.md, v2.md, ...   immutable once written
    .outer_loop/judge/<name>/index.json          versions, hashes, status
    .outer_loop/judge/<name>/rejected.jsonl      candidates that lost, with why

Lifecycle: ``register`` writes a *candidate*; the manual optimizer session
scores candidate vs current on the **select** split (judge_replay.py) and
calls ``decide`` -- which accepts only a candidate that beats the current
version by a margin without breaking the TPR/TNR floors or the unknown
cap, and otherwise rejects it into ``rejected.jsonl`` so the same edit is
not tried twice. The **test** split is never an input here: choosing a
prompt on it would make it a second select split.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import judge_metrics, policy_repo

SEED_DIR = Path(__file__).parent / "judge_seed"
DEFAULT_NAME = "dimension_judge"
MIN_KAPPA_GAIN = 0.02


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _index_path(name: str) -> str:
    return f"judge/{name}/index.json"


def _load_index(base_dir: Path, name: str) -> dict[str, Any]:
    return policy_repo.read_json(base_dir, _index_path(name), {"name": name, "versions": [], "current": None}) or {
        "name": name, "versions": [], "current": None
    }


def _save_index(base_dir: Path, idx: dict[str, Any], extra_files: dict[str, str], message: str) -> str:
    files = dict(extra_files)
    files[_index_path(idx["name"])] = json.dumps(idx, indent=2, sort_keys=True) + "\n"
    return policy_repo.write(base_dir, files, message)


def ensure_seed(base_dir: Path, name: str = DEFAULT_NAME) -> dict[str, Any]:
    """Install the packaged prompt as v1 / current on first use."""
    idx = _load_index(base_dir, name)
    if idx["versions"]:
        return idx
    seed = SEED_DIR / f"{name}.md"
    if not seed.is_file():
        raise FileNotFoundError(f"no packaged judge prompt {name!r} at {seed}")
    text = seed.read_text()
    idx["versions"].append({
        "version": "v1", "sha": prompt_hash(text), "parent": None, "status": "current",
        "rationale": "packaged baseline (judge_seed/%s.md); replaces the grading steps embedded in the audit-cycle scheduled-task prompt" % name,
        "created_at": _now(), "metrics": None,
    })
    idx["current"] = "v1"
    _save_index(base_dir, idx, {f"judge/{name}/v1.md": text}, f"judge prompt {name}: seed v1")
    return idx


def versions(base_dir: Path, name: str = DEFAULT_NAME) -> dict[str, Any]:
    return ensure_seed(base_dir, name)


def get(base_dir: Path, name: str = DEFAULT_NAME, version: Optional[str] = None) -> dict[str, Any]:
    """{'name','version','sha','text','status'} for a version (default current)."""
    idx = ensure_seed(base_dir, name)
    v = version or idx["current"]
    entry = next((e for e in idx["versions"] if e["version"] == v), None)
    if entry is None:
        raise KeyError(f"judge prompt {name!r} has no version {v!r}")
    text = policy_repo.read(base_dir, f"judge/{name}/{v}.md")
    if text is None or prompt_hash(text) != entry["sha"]:
        raise ValueError(f"judge prompt {name}/{v} on disk does not match its recorded hash -- tampered or corrupted")
    return {"name": name, "version": v, "sha": entry["sha"], "text": text, "status": entry["status"]}


def register(
    base_dir: Path, text: str, *, name: str = DEFAULT_NAME, parent: Optional[str] = None, rationale: str = ""
) -> dict[str, Any]:
    """Write ``text`` as the next version, status 'candidate'. Refuses text
    identical to any existing or previously rejected version."""
    idx = ensure_seed(base_dir, name)
    sha = prompt_hash(text)
    for e in idx["versions"]:
        if e["sha"] == sha:
            raise ValueError(f"identical to {name}/{e['version']} (status {e['status']}) -- not registering a duplicate")
    n = 1 + max(int(e["version"][1:]) for e in idx["versions"])
    version = f"v{n}"
    entry = {
        "version": version, "sha": sha, "parent": parent or idx["current"], "status": "candidate",
        "rationale": rationale, "created_at": _now(), "metrics": None,
    }
    idx["versions"].append(entry)
    _save_index(base_dir, idx, {f"judge/{name}/{version}.md": text}, f"judge prompt {name}: register candidate {version}")
    return entry


def decide(
    base_dir: Path, version: str, *, baseline: dict[str, Any], candidate: dict[str, Any], name: str = DEFAULT_NAME,
    min_gain: float = MIN_KAPPA_GAIN, thresh: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Accept or reject a candidate from two ``judge_metrics.summarize``
    results computed on the SELECT split (baseline = current version,
    candidate = this version). Accept iff the candidate's kappa beats the
    baseline's by at least ``min_gain`` and it keeps TPR/TNR above their
    floors and unknown_rate under its cap. A rejection is recorded in
    rejected.jsonl with the numbers."""
    th = judge_metrics.thresholds(thresh)
    idx = ensure_seed(base_dir, name)
    entry = next((e for e in idx["versions"] if e["version"] == version), None)
    if entry is None:
        raise KeyError(f"no such version {name}/{version}")
    if entry["status"] != "candidate":
        raise ValueError(f"{name}/{version} is {entry['status']!r}, only a candidate can be decided")
    reasons: list[str] = []
    kb, kc = baseline.get("kappa"), candidate.get("kappa")
    if kc is None:
        reasons.append("candidate kappa undefined")
    elif kb is not None and kc < kb + min_gain:
        reasons.append(f"kappa {kc:.3f} does not beat baseline {kb:.3f} by {min_gain:g}")
    for key, label in (("tpr", "TPR"), ("tnr", "TNR")):
        v = candidate.get(key)
        if v is None or v < th[f"{key}_min"]:
            reasons.append(f"{label} {'n/a' if v is None else f'{v:.3f}'} below floor {th[f'{key}_min']:g}")
    ur = candidate.get("unknown_rate")
    if ur is None or ur > th["unknown_max"]:
        reasons.append(f"unknown_rate {'n/a' if ur is None else f'{ur:.3f}'} above cap {th['unknown_max']:g}")
    accepted = not reasons
    metrics = {"baseline": _slim(baseline), "candidate": _slim(candidate), "split": "select"}
    entry["metrics"] = metrics
    extra: dict[str, str] = {}
    if accepted:
        for e in idx["versions"]:
            if e["status"] == "current":
                e["status"] = "superseded"
        entry["status"] = "current"
        idx["current"] = version
    else:
        entry["status"] = "rejected"
        prev = policy_repo.read(base_dir, f"judge/{name}/rejected.jsonl") or ""
        rec = {"version": version, "sha": entry["sha"], "at": _now(), "reasons": reasons, "metrics": metrics}
        extra[f"judge/{name}/rejected.jsonl"] = prev + json.dumps(rec, sort_keys=True) + "\n"
    _save_index(base_dir, idx, extra, f"judge prompt {name}: {'accept' if accepted else 'reject'} {version}")
    return {"version": version, "accepted": accepted, "reasons": reasons, "current": idx["current"]}


def _slim(s: dict[str, Any]) -> dict[str, Any]:
    return {k: s.get(k) for k in ("n", "kappa", "kappa_ci", "tpr", "tnr", "unknown_rate", "pass_hat_k")}


def rejected(base_dir: Path, name: str = DEFAULT_NAME) -> list[dict[str, Any]]:
    raw = policy_repo.read(base_dir, f"judge/{name}/rejected.jsonl") or ""
    return [json.loads(l) for l in raw.splitlines() if l.strip()]
