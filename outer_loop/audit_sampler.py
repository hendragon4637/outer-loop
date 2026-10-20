"""
The owner's weekly audit budget, spent on purpose (Level 7 bootstrapping).

About 30 minutes a week cannot label everything the judge grades, so the
owner audits a *sample* of what the judge decided. Three slices with different
jobs -- and the selection probability of every item is logged, because the
estimates are only honest if you know how items were chosen:

* ``random``   -- Poisson sampling with inclusion probability proportional to a
                  weight per judge verdict (PASS weighted most: a false pass is the
                  error that promotes a defect). The ONLY slice usable for the
                  false-pass rate and drift estimates (inverse-probability weights).
* ``targeted`` -- items most likely to expose a judge failure (unknown verdicts, a
                  borderline score, a never-reviewed criterion or dimension). Finds
                  bugs and seeds lessons; never used for rates.
* ``cluster``  -- one representative of >= 3 near-identical judged items (same
                  project, criterion and verdict); one owner decision adjudicates the
                  group.

``mode`` says how the item is reviewed: ``blind`` (the owner judges the artifact
before seeing any judge output -- commit-before-reveal, see review.commit_verdict;
only these labels may move the authority ladder), ``one_tap`` (the judge's critique
is shown and the owner taps agree/disagree) or ``cluster``.

Draws are stored under ``<base>/audit_sampler/draws/`` so a later review can cite
``draw_id`` and ``prob``, and so the same item is not drawn twice while open.
"""
from __future__ import annotations

import json
import math
import os
import random
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import git_ops, judge_metrics, policy_lifecycle, rails, review as review_mod

SECONDS = {"blind": 120, "one_tap": 25, "cluster": 60}
DEFAULT_SPLIT = {"blind": 0.40, "one_tap": 0.40, "cluster": 0.20}  # of the review time
LOW_SCORE, HIGH_SCORE = 0.4, 0.6


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dir(base_dir: Path) -> Path:
    return Path(base_dir) / "audit_sampler"


def _weights() -> dict[str, float]:
    def f(name: str, d: float) -> float:
        try:
            return float(os.environ.get(name, d))
        except ValueError:
            return d
    return {"pass": f("OUTER_LOOP_AUDIT_W_PASS", 1.0), "fail": f("OUTER_LOOP_AUDIT_W_FAIL", 0.25), "unknown": f("OUTER_LOOP_AUDIT_W_UNKNOWN", 0.25)}


# ---------------------------------------------------------------------------
# the pool: judged audit findings nobody has reviewed yet
# ---------------------------------------------------------------------------

def _projects(base_dir: Path) -> list[str]:
    root = Path(base_dir) / "workspace"
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith(".") and p.name not in rails.RESERVED_PROJECTS)


def _verdict(f: dict[str, Any]) -> str:
    v = f.get("verdict")
    if v in ("pass", "fail", "unknown"):
        return v
    return "pass" if f.get("pass") or f.get("passed") else "fail"


def judged_findings(base_dir: Path, project_ids: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Every audit finding on file, flattened, with the judge configuration."""
    out = []
    for pid in project_ids or _projects(base_dir):
        audits = Path(base_dir) / "workspace" / pid / git_ops.OUTER_LOOP_DIR / "audits"
        if not audits.is_dir():
            continue
        domain = policy_lifecycle.project_domain(Path(base_dir), pid) or "default"
        for ad in sorted(audits.iterdir()):
            fp = ad / "findings.json"
            if not fp.is_file():
                continue
            try:
                findings = json.loads(fp.read_text())
            except json.JSONDecodeError:
                continue
            for f in findings:
                out.append({
                    "item_id": f"{pid}/{ad.name}/{f['acceptance_criterion_id']}", "project_id": pid, "audit_id": ad.name,
                    "criterion": f["acceptance_criterion_id"], "verdict": _verdict(f), "dimension": f.get("dimension"),
                    "score": f.get("score"), "statement": f.get("statement"), "domain": domain,
                    "judge_model": f.get("judge_model"), "judge_prompt_version": f.get("judge_prompt_version"),
                    "policy_snapshot": f.get("policy_snapshot"), "commit_sha": f.get("commit_sha"),
                })
    return out


def _reviewed_keys(base_dir: Path, project_ids: list[str]) -> set[str]:
    done = set()
    for pid in project_ids:
        ws = Path(base_dir) / "workspace" / pid
        if ws.is_dir():
            for r in review_mod.list_reviews(ws):
                if r.get("scope") == "audit":
                    done.add(f"{pid}/{r['scope_id']}/{r['acceptance_criterion_id']}")
    return done


def _open_draw_keys(base_dir: Path) -> set[str]:
    keys = set()
    d = _dir(base_dir) / "draws"
    if d.is_dir():
        for p in d.glob("*.json"):
            try:
                rec = json.loads(p.read_text())
            except json.JSONDecodeError:
                continue
            keys |= {i["item_id"] for i in rec.get("items", [])}
    return keys


def pool(base_dir: Path, project_ids: Optional[list[str]] = None, *, exclude_open_draws: bool = True) -> list[dict[str, Any]]:
    pids = project_ids or _projects(base_dir)
    reviewed = _reviewed_keys(base_dir, pids)
    opened = _open_draw_keys(base_dir) if exclude_open_draws else set()
    return [f for f in judged_findings(base_dir, pids) if f["item_id"] not in reviewed and f["item_id"] not in opened]


# ---------------------------------------------------------------------------
# planning and drawing
# ---------------------------------------------------------------------------

def plan_week(minutes: float = 30.0, *, overhead_min: float = 5.0, split: Optional[dict[str, float]] = None) -> dict[str, Any]:
    """How many items of each mode fit the owner's time. The per-item seconds
    are assumptions (blind 120, one-tap 25, cluster 60) -- measure your own in
    the first week and pass them via OUTER_LOOP_AUDIT_SECONDS_<MODE>."""
    split = split or DEFAULT_SPLIT
    secs = {m: float(os.environ.get(f"OUTER_LOOP_AUDIT_SECONDS_{m.upper()}", SECONDS[m])) for m in SECONDS}
    budget = max(0.0, (minutes - overhead_min) * 60)
    counts = {m: int(budget * split.get(m, 0) // secs[m]) for m in SECONDS}
    return {"minutes": minutes, "overhead_min": overhead_min, "seconds_per_item": secs, "counts": counts, "assumed": True}


def _inclusion_probs(items: list[dict[str, Any]], k: int) -> list[float]:
    w = _weights()
    ws = [w.get(i["verdict"], 0.25) for i in items]
    total = sum(ws) or 1.0
    probs = [min(1.0, k * x / total) for x in ws]
    # one redistribution pass so probabilities capped at 1 do not leave the expected size short
    capped = sum(1 for p in probs if p >= 1.0)
    if capped and capped < len(items):
        rest = sum(x for x, p in zip(ws, probs) if p < 1.0) or 1.0
        probs = [1.0 if p >= 1.0 else min(1.0, (k - capped) * x / rest) for x, p in zip(ws, probs)]
    return probs


def _targeted_score(f: dict[str, Any], seen_criteria: set[str], seen_dims: set[str]) -> float:
    s = 0.0
    if f["verdict"] == "unknown":
        s += 3.0
    sc = f.get("score")
    if isinstance(sc, (int, float)) and LOW_SCORE <= sc <= HIGH_SCORE:
        s += 1.5
    if f["criterion"] not in seen_criteria:
        s += 1.0
    if f.get("dimension") and f["dimension"] not in seen_dims:
        s += 1.0
    return s


def draw(
    base_dir: Path, *, minutes: float = 30.0, project_ids: Optional[list[str]] = None, seed: Optional[int] = None,
    counts: Optional[dict[str, int]] = None, persist: bool = True,
) -> dict[str, Any]:
    """Draw this week's audit list. Random items are Poisson-sampled with the
    logged inclusion probability ``prob``; the rest of the budget goes to
    targeted and cluster items. Returns the draw (also written to disk)."""
    base_dir = Path(base_dir)
    plan = plan_week(minutes)
    want = {**plan["counts"], **(counts or {})}
    seed = seed if seed is not None else int(uuid.uuid4().int % (2**31))
    rng = random.Random(seed)
    pl = pool(base_dir, project_ids)
    pids = project_ids or _projects(base_dir)
    taken: set[str] = set()
    items: list[dict[str, Any]] = []

    # random slice: blind first, then one-tap, from one Poisson sample
    n_random = want["blind"] + want["one_tap"]
    if pl and n_random:
        probs = _inclusion_probs(pl, n_random)
        picked = [(f, p) for f, p in zip(pl, probs) if rng.random() < p]
        rng.shuffle(picked)
        for idx, (f, p) in enumerate(picked):
            mode = "blind" if idx < want["blind"] else "one_tap"
            items.append({**f, "slice": "random", "mode": mode, "prob": round(p, 6)})
            taken.add(f["item_id"])

    # targeted slice: the remaining one-tap capacity that the Poisson draw did not fill
    reviewed_before = _reviewed_keys(base_dir, pids)
    seen_criteria = {k.rsplit("/", 1)[1] for k in reviewed_before}
    seen_dims = {f["dimension"] for f in judged_findings(base_dir, pids) if f["item_id"] in reviewed_before and f.get("dimension")}
    n_targeted = max(0, want["one_tap"] - sum(1 for i in items if i["mode"] == "one_tap"))
    ranked = sorted((f for f in pl if f["item_id"] not in taken), key=lambda f: (-_targeted_score(f, seen_criteria, seen_dims), f["item_id"]))
    for f in ranked[:n_targeted]:
        sc = _targeted_score(f, seen_criteria, seen_dims)
        if sc <= 0:
            break
        items.append({**f, "slice": "targeted", "mode": "one_tap", "prob": None, "targeted_score": sc})
        taken.add(f["item_id"])

    # cluster slice: one representative per cluster of >= 3
    clusters: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for f in pl:
        if f["item_id"] not in taken:
            clusters.setdefault((f["project_id"], f["criterion"], f["verdict"]), []).append(f)
    big = sorted((v for v in clusters.values() if len(v) >= 3), key=lambda v: -len(v))
    for v in big[: want["cluster"]]:
        rep = sorted(v, key=lambda f: f["audit_id"])[-1]
        items.append({**rep, "slice": "cluster", "mode": "cluster", "prob": None, "cluster_size": len(v), "cluster_members": [m["item_id"] for m in v]})

    draw_id = f"draw-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{uuid.uuid4().hex[:6]}"
    for i in items:
        i["draw_id"] = draw_id
        if i["mode"] == "blind":  # the session must not show the judge's output until the owner's verdict is committed
            i["verdict_hidden_until_commit"] = True
    rec = {
        "draw_id": draw_id, "at": _now(), "seed": seed, "plan": plan, "weights": _weights(), "pool_size": len(pl), "items": items,
        "expected_minutes": round(sum(SECONDS[i["mode"]] for i in items) / 60 + plan["overhead_min"], 1),
    }
    if persist:
        p = _dir(base_dir) / "draws" / f"{draw_id}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, indent=2, default=str))
    return _redact(rec)


def _redact(rec: dict[str, Any]) -> dict[str, Any]:
    """The copy handed to the reviewing session: a blind item shows what was
    judged, never the verdict (fetch it with ``reveal`` after committing)."""
    out = dict(rec)
    out["items"] = [
        {k: v for k, v in i.items() if not (i.get("verdict_hidden_until_commit") and k in ("verdict", "score"))} for i in rec["items"]
    ]
    return out


def load_draw(base_dir: Path, draw_id: str) -> dict[str, Any]:
    p = _dir(base_dir) / "draws" / f"{draw_id}.json"
    if not p.is_file():
        raise FileNotFoundError(f"no such draw: {draw_id}")
    return json.loads(p.read_text())


def reveal(base_dir: Path, draw_id: str, item_id: str, commit_id: Optional[str] = None) -> dict[str, Any]:
    """The judge's verdict and reason for one drawn item. A ``blind`` item needs
    the ``commit_id`` of the owner's committed verdict (review.commit_verdict) --
    that is the commit-before-reveal rule, enforced here."""
    base_dir = Path(base_dir)
    rec = load_draw(base_dir, draw_id)
    item = next((i for i in rec["items"] if i["item_id"] == item_id), None)
    if item is None:
        raise ValueError(f"{item_id} is not in {draw_id}")
    if item["mode"] == "blind":
        if not commit_id:
            raise PermissionError("blind item: commit the owner's verdict first (audit_commit_verdict) and pass its commit_id")
        pid = item["project_id"]
        c = review_mod.load_commit(Path(base_dir) / "workspace" / pid, commit_id)
        if (c["scope_id"], c["acceptance_criterion_id"]) != (item["audit_id"], item["criterion"]):
            raise PermissionError("that commit is for a different finding")
    fp = Path(base_dir) / "workspace" / item["project_id"] / git_ops.OUTER_LOOP_DIR / "audits" / item["audit_id"] / "findings.json"
    finding = next(f for f in json.loads(fp.read_text()) if f["acceptance_criterion_id"] == item["criterion"])
    log = _dir(base_dir) / "reveals.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as fh:
        fh.write(json.dumps({"at": _now(), "draw_id": draw_id, "item_id": item_id, "commit_id": commit_id}) + "\n")
    return {"item_id": item_id, "verdict": _verdict(finding), "reason": finding.get("reason"), "score": finding.get("score"), "selection": selection_of(item)}


def selection_of(item: dict[str, Any]) -> dict[str, Any]:
    return {"draw_id": item["draw_id"], "slice": item["slice"], "prob": item.get("prob"), "mode": item["mode"]}


# ---------------------------------------------------------------------------
# estimates from what the owner has actually labelled
# ---------------------------------------------------------------------------

def labels(base_dir: Path, project_ids: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Every audit review joined with the judge's finding (oldest first)."""
    base_dir = Path(base_dir)
    pids = project_ids or _projects(base_dir)
    by_key = {f["item_id"]: f for f in judged_findings(base_dir, pids)}
    out = []
    for pid in pids:
        ws = base_dir / "workspace" / pid
        if not ws.is_dir():
            continue
        for r in review_mod.list_reviews(ws):
            if r.get("scope") != "audit":
                continue
            f = by_key.get(f"{pid}/{r['scope_id']}/{r['acceptance_criterion_id']}")
            if f is None:
                continue
            out.append({
                "project_id": pid, "audit_id": r["scope_id"], "criterion": r["acceptance_criterion_id"], "human_pass": bool(r["human_pass"]),
                "judge_verdict": f["verdict"], "provenance": r.get("provenance"), "selection": r.get("selection") or {}, "reviewed_at": r["reviewed_at"],
                "domain": f["domain"], "judge_model": f["judge_model"], "judge_prompt_version": f["judge_prompt_version"],
                "policy_snapshot": f["policy_snapshot"], "reviewer": r.get("reviewer", ""),
            })
    return sorted(out, key=lambda l: l["reviewed_at"])


def false_pass_estimate(random_pass_labels: list[dict[str, Any]]) -> dict[str, Any]:
    """Inverse-probability (Hajek) estimate of P(owner fails it | judge passed it)
    from blind random-slice PASS labels, with the Kish effective sample size and
    a Wilson upper bound on it. ``prob`` missing -> weight 1."""
    if not random_pass_labels:
        return {"n": 0, "n_eff": 0.0, "rate": None, "upper95": None}
    ws = [1.0 / max(1e-9, (l.get("selection") or {}).get("prob") or 1.0) for l in random_pass_labels]
    ys = [0 if l["human_pass"] else 1 for l in random_pass_labels]
    sw = sum(ws)
    rate = sum(w * y for w, y in zip(ws, ys)) / sw
    n_eff = sw * sw / sum(w * w for w in ws)
    hi = judge_metrics.wilson_interval(round(rate * n_eff), max(1, round(n_eff)))
    return {"n": len(ys), "n_eff": round(n_eff, 2), "rate": round(rate, 4), "upper95": round(hi[1], 4) if hi else None}


def clean_bound(n_clean: int, confidence: float = 0.95) -> float:
    """Upper bound on the false-pass rate after ``n_clean`` consecutive clean
    labels (rule of three generalised: 1 - (1-c)^(1/n)). 29 clean -> < 10%."""
    if n_clean <= 0:
        return 1.0
    return 1 - (1 - confidence) ** (1 / n_clean)
