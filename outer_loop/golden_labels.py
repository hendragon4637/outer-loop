"""
Golden-set labelling workflow (Level 7 plan, Gate 1): turns the flat golden
store into something a judge can be *measured* against.

Additive fields on existing golden records (old records stay valid):

  case level
    split                "train" | "select" | "test" -- assigned once, frozen
  per entry of golden_evaluation_result
    dimension            rubric dimension the criterion belongs to
    anti_criteria        [str] behaviours that must NOT be credited
    labels               [{rater, pass, at, round}] -- every human label, in
                         order; ``pass`` may be null (the human also says
                         "cannot tell")
    reference_verdict    the agreed answer (null while in conflict)
    label_status         legacy | single | double | adjudicated | conflict

Rules
-----
* Splits are 20/40/40 train/select/test (plan), stratified by the case's
  pass/fail class, and **frozen** at first assignment: later additions never
  reshuffle existing cases, so a prompt tuned on ``select`` cannot be
  silently re-scored on cases it has already seen as ``test``.
* ``train`` is the only split a policy lesson may be derived from or
  retrieved against (``policy_retrievable``); ``select`` picks between
  candidates; ``test`` is touched only to report a round.
* A single human label is provisional. ``double`` means two different raters
  agree; a disagreement is ``conflict`` until an ``adjudicator`` rater
  settles it. Only ``double``/``adjudicated`` items count toward the
  20 -> 40 milestones, and when they settle, the entry's legacy ``pass``
  is synced to the reference so golden_runner keeps working unchanged.
* A relabel by the *same* rater (a later ``round``) is what intra-rater
  kappa is computed from.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import flags, git_ops, judge_metrics, review as review_mod
from .golden import GOLDEN_SUBDIR, NORTHSTAR_GOLDEN_SUBDIR

SPLITS = ("train", "select", "test")
DEFAULT_RATIOS = (0.2, 0.4, 0.4)
# Labels that did not come from a blind review of a real judged artifact. They
# feed the learning loop (dream, benefit gate) but never the authority ladder
# or Gate 1 (`blind_pairs` counts only provenance == "blind").
SEED_PROVENANCE = ("interview", "synthetic")
SEED_RATIOS = (0.5, 0.25, 0.25)  # calibration sets are small; keep train big enough to learn from
CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
MAX_CASE_FILES = 50
CASES_DIR = "cases"
MILESTONES = (20, 40)
ADJUDICATOR_PREFIX = "adjudicator"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _subdir(scope: str) -> str:
    if scope not in ("run", "audit"):
        raise ValueError(f"scope must be 'run' or 'audit', got {scope!r}")
    return GOLDEN_SUBDIR if scope == "run" else NORTHSTAR_GOLDEN_SUBDIR


def _golden_dir(base_dir: Path, project_id: str, scope: str) -> Path:
    return Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / _subdir(scope)


def load_cases(base_dir: Path, project_id: str, scope: str = "audit") -> dict[str, dict[str, Any]]:
    d = _golden_dir(base_dir, project_id, scope)
    if not d.is_dir():
        return {}
    return {p.stem: json.loads(p.read_text()) for p in sorted(d.glob("*.json"))}


def _write_cases(base_dir: Path, project_id: str, scope: str, cases: dict[str, dict[str, Any]], message: str) -> None:
    if not cases:
        return
    ws = Path(base_dir) / "workspace" / project_id
    if not ws.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    sub = _subdir(scope)
    git_ops.write_and_commit_outer_loop_files(
        ws, {f"{sub}/{cid}.json": git_ops.dump_json(c) for cid, c in cases.items()}, message=message
    )


# ---------------------------------------------------------------------------
# splits
# ---------------------------------------------------------------------------

def case_class(case: dict[str, Any]) -> str:
    res = case.get("golden_evaluation_result") or []
    vals = {bool(r.get("pass")) for r in res}
    return "pass" if vals == {True} else ("fail" if vals == {False} else "mixed")


def _h(seed: str, case_id: str) -> int:
    return int(hashlib.sha256(f"{seed}:{case_id}".encode()).hexdigest(), 16)


def group_of(cid: str, case: dict[str, Any]) -> str:
    """The unit that must not straddle splits: all criteria captured from the
    same audit / run (same artifact) or an explicit ``group`` (e.g. an app or
    a cluster of near-duplicate artifacts). Review C12: splitting per case let
    the same artifact's criteria land in train *and* test."""
    return str(case.get("group") or case.get("audit_id") or case.get("run_id") or cid)


def assign_splits(
    base_dir: Path, project_id: str, *, scope: str = "audit", ratios: tuple[float, float, float] = DEFAULT_RATIOS,
    seed: str = "outer-loop",
) -> dict[str, Any]:
    """Assign a split to every case that has none. Existing assignments are
    never touched. New cases are dealt (in a stable hash order) to whichever
    split is furthest below its target share *within the case's pass/fail
    class*, so each split stays class-balanced as the set grows.

    With OUTER_LOOP_L7_PROVENANCE on, the unit dealt is a *group* (see
    ``group_of``): a case whose group already has an assigned member inherits
    that split, and the cases of a new group are dealt together."""
    if abs(sum(ratios) - 1.0) > 1e-9:
        raise ValueError("ratios must sum to 1")
    cases = load_cases(base_dir, project_id, scope)
    grouped = flags.enabled("OUTER_LOOP_L7_PROVENANCE")
    counts: dict[tuple[str, str], int] = {}
    for c in cases.values():
        if c.get("split") in SPLITS:
            counts[(case_class(c), c["split"])] = counts.get((case_class(c), c["split"]), 0) + 1
    group_split: dict[str, str] = {}
    if grouped:
        for cid, c in cases.items():
            if c.get("split") in SPLITS:
                group_split.setdefault(group_of(cid, c), c["split"])
    todo = sorted((cid for cid, c in cases.items() if c.get("split") not in SPLITS), key=lambda cid: _h(seed, group_of(cid, cases[cid]) if grouped else cid))
    changed: dict[str, dict[str, Any]] = {}
    for cid in todo:
        cls = case_class(cases[cid])
        g = group_of(cid, cases[cid])
        if grouped and g in group_split:
            split = group_split[g]
        else:
            total = sum(counts.get((cls, s), 0) for s in SPLITS) + 1
            best = max(
                range(len(SPLITS)),
                key=lambda i: (ratios[i] * total - counts.get((cls, SPLITS[i]), 0), -i),
            )
            split = SPLITS[best]
            if grouped:
                group_split[g] = split
        counts[(cls, split)] = counts.get((cls, split), 0) + 1
        cases[cid]["split"] = split
        changed[cid] = cases[cid]
    _write_cases(base_dir, project_id, scope, changed, f"outer-loop: assign golden splits ({len(changed)} cases)")
    return {
        "assigned": {cid: c["split"] for cid, c in changed.items()},
        "counts": {s: sum(1 for c in cases.values() if c.get("split") == s) for s in SPLITS},
    }


def split_of(base_dir: Path, project_id: str, case_id: str, scope: str = "audit") -> Optional[str]:
    return (load_cases(base_dir, project_id, scope).get(case_id) or {}).get("split")


def policy_retrievable(case: dict[str, Any]) -> bool:
    """Leakage rule: only train-split cases may seed or be retrieved as a
    lesson. Unassigned cases fail closed."""
    return case.get("split") == "train"


# ---------------------------------------------------------------------------
# labels
# ---------------------------------------------------------------------------

def _entry(case: dict[str, Any], criterion_id: str) -> dict[str, Any]:
    for r in case.get("golden_evaluation_result") or []:
        if r.get("acceptance_criterion_id") == criterion_id:
            return r
    raise KeyError(f"case {case.get('case_id')!r} has no criterion {criterion_id!r}")


def _latest_by_rater(labels: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for l in labels:
        if l["rater"] not in out or l["round"] >= out[l["rater"]]["round"]:
            out[l["rater"]] = l
    return out


def resolve(entry: dict[str, Any]) -> dict[str, Any]:
    """Pure: {'status', 'reference'} for one golden_evaluation_result entry."""
    labels = entry.get("labels") or []
    if not labels:
        return {"status": "legacy", "reference": entry.get("pass")}
    latest = _latest_by_rater(labels)
    adj = [l for r, l in latest.items() if r.lower().startswith(ADJUDICATOR_PREFIX)]
    if adj:
        return {"status": "adjudicated", "reference": adj[-1]["pass"]}
    humans = [l for l in latest.values()]
    if len(humans) == 1:
        return {"status": "single", "reference": humans[0]["pass"]}
    vals = {l["pass"] for l in humans}
    if len(vals) == 1:
        return {"status": "double", "reference": vals.pop()}
    return {"status": "conflict", "reference": None}


def add_label(
    base_dir: Path, project_id: str, case_id: str, criterion_id: str, rater: str, passed: Optional[bool], *,
    scope: str = "audit", reason: str = "", dimension: Optional[str] = None, anti_criteria: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Record one human label. The capture-time verdict counts as rater
    ``original``'s round-1 label the first time any label is added, so a
    second *different* rater makes the item ``double`` and the same rater
    relabelling (rater="original") feeds intra-rater kappa."""
    if not rater:
        raise ValueError("rater is required")
    cases = load_cases(base_dir, project_id, scope)
    if case_id not in cases:
        raise FileNotFoundError(f"no golden case {case_id!r} in {project_id}/{_subdir(scope)}")
    case = cases[case_id]
    entry = _entry(case, criterion_id)
    labels = entry.setdefault("labels", [])
    if not labels:
        labels.append({"rater": "original", "pass": bool(entry.get("pass")), "at": None, "round": 1, "implicit": True})
    rnd = 1 + max([l["round"] for l in labels if l["rater"] == rater], default=0)
    labels.append({"rater": rater, "pass": passed, "at": _now(), "round": rnd, **({"reason": reason} if reason else {})})
    if dimension:
        entry["dimension"] = dimension
    if anti_criteria is not None:
        entry["anti_criteria"] = list(anti_criteria)
    res = resolve(entry)
    entry["label_status"] = res["status"]
    entry["reference_verdict"] = res["reference"]
    if res["status"] in ("double", "adjudicated") and res["reference"] is not None:
        entry["pass"] = bool(res["reference"])  # keep golden_runner (reads `pass`) consistent
    _write_cases(base_dir, project_id, scope, {case_id: case}, f"outer-loop: golden label {case_id}/{criterion_id} by {rater}")
    return {"case_id": case_id, "criterion": criterion_id, "label_status": res["status"], "reference_verdict": res["reference"], "round": rnd}


def iter_entries(cases: dict[str, dict[str, Any]]):
    for cid, case in cases.items():
        for e in case.get("golden_evaluation_result") or []:
            yield cid, case, e


def stats(base_dir: Path, project_id: str, scope: str = "audit") -> dict[str, Any]:
    cases = load_cases(base_dir, project_id, scope)
    by_status: dict[str, int] = {}
    by_split: dict[str, int] = {s: 0 for s in SPLITS}
    by_split["unassigned"] = 0
    inter: list[tuple[Any, Any]] = []
    intra: list[tuple[Any, Any]] = []
    dims: dict[str, int] = {}
    for cid, case, e in iter_entries(cases):
        st = e.get("label_status") or resolve(e)["status"]
        by_status[st] = by_status.get(st, 0) + 1
        by_split[case.get("split") if case.get("split") in SPLITS else "unassigned"] += 1
        dims[e.get("dimension") or "(none)"] = dims.get(e.get("dimension") or "(none)", 0) + 1
        labels = e.get("labels") or []
        first = {}
        for l in sorted(labels, key=lambda x: x["round"]):
            first.setdefault(l["rater"], l)
        distinct = [r for r in first if not r.lower().startswith(ADJUDICATOR_PREFIX)]
        if len(distinct) >= 2:
            a, b = first[distinct[0]], first[distinct[1]]
            inter.append((a["pass"], b["pass"]))
        for r, l1 in first.items():
            later = [l for l in labels if l["rater"] == r and l["round"] > 1]
            if later:
                intra.append((l1["pass"], max(later, key=lambda x: x["round"])["pass"]))
    by_prov: dict[str, int] = {}
    for _cid, _case, _e in iter_entries(cases):
        k = _e.get("provenance") or _case.get("provenance") or "unknown"
        by_prov[k] = by_prov.get(k, 0) + 1
    trusted = by_status.get("double", 0) + by_status.get("adjudicated", 0)
    next_ms = next((m for m in MILESTONES if trusted < m), None)
    return {
        "entries": sum(by_status.values()),
        "by_status": by_status,
        "by_split": by_split,
        "by_dimension": dims,
        "by_provenance": by_prov,
        "trusted": trusted,
        "milestone": {"targets": list(MILESTONES), "next": next_ms, "remaining": (next_ms - trusted) if next_ms else 0},
        "inter_rater_kappa": judge_metrics.inter_rater_kappa(inter),
        "inter_rater_n": len(inter),
        "intra_rater_kappa": judge_metrics.intra_rater_kappa(intra),
        "intra_rater_n": len(intra),
    }


def label_queue(base_dir: Path, project_id: str, *, scope: str = "audit", limit: int = 20) -> list[dict[str, Any]]:
    """What a human should label next, most valuable first:
    1. conflicts needing an adjudicator,
    2. single-labelled entries needing a second rater,
    3. audit findings the judge called ``unknown`` that nobody has reviewed
       (candidate new golden entries)."""
    items: list[dict[str, Any]] = []
    cases = load_cases(base_dir, project_id, scope)
    for cid, case, e in iter_entries(cases):
        st = e.get("label_status") or resolve(e)["status"]
        if st == "conflict":
            items.append({"kind": "adjudicate", "priority": 1, "case_id": cid, "criterion": e["acceptance_criterion_id"], "split": case.get("split")})
        elif st in ("legacy", "single") and (e.get("provenance") or case.get("provenance")) not in SEED_PROVENANCE:
            items.append({"kind": "second_label", "priority": 2, "case_id": cid, "criterion": e["acceptance_criterion_id"], "split": case.get("split")})
    ws = Path(base_dir) / "workspace" / project_id
    audits = ws / git_ops.OUTER_LOOP_DIR / "audits"
    if audits.is_dir():
        reviewed = {(r["scope_id"], r["acceptance_criterion_id"]) for r in review_mod.list_reviews(ws)}
        for ad in sorted(audits.iterdir()):
            fp = ad / "findings.json"
            if not fp.is_file():
                continue
            for f in json.loads(fp.read_text()):
                if f.get("verdict") == "unknown" and (ad.name, f["acceptance_criterion_id"]) not in reviewed:
                    items.append({"kind": "label_unknown_finding", "priority": 3, "audit_id": ad.name, "criterion": f["acceptance_criterion_id"], "reason": f.get("reason", "")[:200]})
    items.sort(key=lambda i: (i["priority"], str(i.get("case_id") or i.get("audit_id")), i["criterion"]))
    return items[: max(0, limit)]


def _safe_rel(name: str) -> str:
    raw = str(name).replace("\\", "/")
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise ValueError(f"unsafe artifact path {name!r} (absolute)")
    n = raw.strip("/")
    parts = n.split("/")
    if not n or len(n) > 200 or any(p in ("", ".", "..") for p in parts) or parts[0].startswith(".") or n.startswith(".outer_loop"):
        raise ValueError(f"unsafe artifact path {name!r}")
    return n


def seed_inbox(base_dir: Path) -> Path:
    """The only place ``artifact_paths`` may read from (OUTER_LOOP_SEED_INBOX, default
    ``<base>/seed_inbox``). A tool argument must never be able to copy an arbitrary
    server file (a key, a .env) into a repo a judge can read."""
    raw = os.environ.get("OUTER_LOOP_SEED_INBOX", "").strip()
    return Path(raw).expanduser() if raw else Path(base_dir) / "seed_inbox"


def seed_ratios() -> tuple[float, float, float]:
    raw = os.environ.get("OUTER_LOOP_SEED_SPLIT_RATIOS", "")
    try:
        r = tuple(float(x) for x in raw.split(",")) if raw.strip() else SEED_RATIOS
        if len(r) == 3 and abs(sum(r) - 1.0) < 1e-9 and all(x > 0 for x in r):
            return r  # type: ignore[return-value]
    except ValueError:
        pass
    return SEED_RATIOS


def create_case(
    base_dir: Path, project_id: str, case_id: str, *, criteria: list[dict[str, Any]], provenance: str, rater: str,
    artifact_files: Optional[dict[str, str]] = None, artifact_paths: Optional[list[str]] = None, copy_from: Optional[dict[str, Any]] = None,
    group: Optional[str] = None, split: Optional[str] = None, scope: str = "audit", domain: Optional[str] = None, assign: bool = True,
) -> dict[str, Any]:
    """Create one golden case from an artifact that did not come from a run or an
    audit: a worked example from an interview, or a planted-fault artifact from the
    simulator. The artifact files are committed into the project's own repo under
    ``cases/<case_id>/`` and the case is anchored to that commit, so a judge replay
    can read exactly what the labeller saw.

    criteria: [{id, statement, pass, reason?, dimension?, classification?, anti_criteria?}]
    provenance: ``interview`` | ``synthetic`` (never ``blind``: that is earned by the
    commit-before-reveal protocol and is the only label the authority ladder counts).
    Sources for the artifact (at least one file overall): ``artifact_files`` {relpath: text},
    ``artifact_paths`` [files inside the seed inbox on this device], ``copy_from`` {project_id, ref, paths}
    (files of another project at a commit, e.g. a real output shown in an interview).
    ``group`` keeps near-duplicates in one split; ``split`` forces a split (use
    ``test`` to hold a whole fault family out)."""
    from .references import ARTIFACT_MAX_BYTES  # local: keep import graph unchanged for callers

    base_dir = Path(base_dir)
    if provenance not in SEED_PROVENANCE:
        raise ValueError(f"provenance must be one of {SEED_PROVENANCE} (a blind label is earned by commit_verdict, not created)")
    if not CASE_ID_RE.match(case_id or ""):
        raise ValueError(f"case_id must match {CASE_ID_RE.pattern}")
    if not rater or not str(rater).strip():
        raise ValueError("rater is required")
    if split is not None and split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}")
    if not criteria:
        raise ValueError("at least one criterion is required")
    ws = base_dir / "workspace" / project_id
    if not ws.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    if case_id in load_cases(base_dir, project_id, scope):
        raise ValueError(f"case {case_id!r} already exists in {project_id} (cases are never overwritten)")
    seen: set[str] = set()
    for c in criteria:
        if not c.get("id") or not str(c.get("statement") or "").strip() or "pass" not in c or c["pass"] is None:
            raise ValueError("each criterion needs id, statement and a boolean pass")
        if c["id"] in seen:
            raise ValueError(f"duplicate criterion id {c['id']!r}")
        seen.add(c["id"])
    blobs: dict[str, bytes] = {}
    for name, text in (artifact_files or {}).items():
        blobs[_safe_rel(name)] = str(text).encode("utf-8")
    inbox = seed_inbox(base_dir)
    for pth in artifact_paths or []:
        src = Path(pth).expanduser().resolve()
        if inbox.resolve() not in src.parents:
            raise ValueError(f"artifact_paths must be files inside the seed inbox {inbox} (got {pth!r}); put the file there first")
        if not src.is_file():
            raise FileNotFoundError(f"artifact path is not a file: {pth}")
        blobs[_safe_rel(src.name)] = src.read_bytes()
    if copy_from:
        src_ws = base_dir / "workspace" / str(copy_from.get("project_id") or "")
        ref = str(copy_from.get("ref") or "master")
        if not src_ws.exists() or not re.match(r"^[A-Za-z0-9._/-]{1,100}$", ref):
            raise ValueError("copy_from needs an existing project_id and a plain git ref")
        for pth in copy_from.get("paths") or []:
            rel = _safe_rel(pth)
            out = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=src_ws, capture_output=True)
            if out.returncode != 0:
                raise FileNotFoundError(f"{copy_from.get('project_id')}@{ref} has no file {rel!r}")
            blobs[rel] = out.stdout
    if not blobs:
        raise ValueError("a case needs at least one artifact file (artifact_files, artifact_paths or copy_from)")
    if len(blobs) > MAX_CASE_FILES:
        raise ValueError(f"at most {MAX_CASE_FILES} artifact files per case")
    for name, data in blobs.items():
        if len(data) > ARTIFACT_MAX_BYTES:
            raise ValueError(f"{name!r} is over the {ARTIFACT_MAX_BYTES}-byte OUTER_LOOP_ARTIFACT_MAX_BYTES limit")
    adir = f"{CASES_DIR}/{case_id}"
    for name, data in blobs.items():
        dest = ws / adir / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    git_ops._run_git(["add", "--", adir], cwd=ws)
    git_ops._run_git(["commit", "-m", f"outer-loop: calibration case {case_id} ({provenance})"], cwd=ws)
    sha = git_ops.get_commit_sha(ws)
    now = _now()
    entries = [{
        "acceptance_criterion_id": c["id"], "pass": bool(c["pass"]), "reason": str(c.get("reason") or ""), "dimension": c.get("dimension"),
        "anti_criteria": list(c.get("anti_criteria") or []),
        "labels": [{"rater": rater, "pass": bool(c["pass"]), "at": now, "round": 1}], "label_status": "single",
        "reference_verdict": bool(c["pass"]), "provenance": provenance,
    } for c in criteria]
    case = {
        "case_id": case_id, "source_commit": sha, "artifact_dir": adir, "provenance": provenance, "group": group or case_id, "created_at": now, "created_by": rater,
        "task_spec": {
            "kind": "calibration", "domain": domain,
            "acceptance_criteria": [{"id": c["id"], "statement": c["statement"], "classification": c.get("classification"), "dimension": c.get("dimension")} for c in criteria],
        },
        "golden_evaluation_result": entries,
        **({"split": split} if split else {}),
    }
    _write_cases(base_dir, project_id, scope, {case_id: case}, f"outer-loop: calibration golden case {case_id}")
    assigned = None
    if assign:
        assigned = assign_splits(base_dir, project_id, scope=scope, ratios=seed_ratios())["assigned"].get(case_id) or split
    return {"case_id": case_id, "source_commit": sha, "files": sorted(blobs), "criteria": len(entries), "split": assigned or split, "provenance": provenance}


def blind_pairs(base_dir: Path, project_id: str, scope: str = "audit") -> list[tuple[Any, Any]]:
    """(human, judge) pairs from entries whose label is ``blind`` -- the only
    labels the authority ladder and Gate 1 may count (a ``discussed`` label was
    shaped by the judge it is supposed to grade). Entries without a recorded
    judge verdict are skipped."""
    out = []
    for _cid, case, e in iter_entries(load_cases(base_dir, project_id, scope)):
        if (e.get("provenance") or case.get("provenance")) == "blind" and e.get("judge_verdict") is not None:
            out.append((bool(e.get("pass")), e.get("judge_verdict")))
    return out
