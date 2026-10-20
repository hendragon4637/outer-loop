"""
Curriculum (Level 7 plan, Gate 2 item 5; the transferable idea from Agent0):
find the frontier -- criteria the judge gets right sometimes but not
reliably -- and turn it into a short brief for labelling new golden cases,
and retire saturated goldens into a regression suite.

Nothing here trains anything and nothing here labels: the output is a packet
a human (or a Desktop session) uses to *find* 3-5 new artifacts near the
frontier, which the operator then labels through golden_labels. Frontier
analysis reads replays on ``train`` and ``select`` only; ``test`` is never
read, so a curriculum cannot leak held-out items into authoring decisions.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from . import benefit_gate, git_ops, golden_labels, judge_replay

CUR_DIR = "curriculum"
ALLOWED_SPLITS = ("train", "select")


def _ws(base_dir: Path, project_id: str) -> Path:
    ws = Path(base_dir) / "workspace" / project_id
    if not ws.exists():
        raise FileNotFoundError(f"no such project: {project_id}")
    return ws


def _complete_replays(base_dir: Path, project_id: str, scope: str) -> list[dict[str, Any]]:
    ws = _ws(base_dir, project_id)
    d = ws / git_ops.OUTER_LOOP_DIR / judge_replay.REPLAY_DIR
    out = []
    if not d.is_dir():
        return out
    for r in sorted(d.iterdir()):
        if not (r / "replay.json").is_file():
            continue
        h = json.loads((r / "replay.json").read_text())
        if h["split"] in ALLOWED_SPLITS and h["scope"] == scope and not h["replay_id"].startswith("gate-"):
            out.append(h)
    return sorted(out, key=lambda h: h["created_at"])


def item_stats(base_dir: Path, project_id: str, *, scope: str = "audit") -> dict[str, dict[str, Any]]:
    """Per (case/criterion): trial-level accuracy across all complete train/select replays."""
    stats: dict[str, dict[str, Any]] = {}
    for h in _complete_replays(base_dir, project_id, scope):
        try:
            _, items = benefit_gate._items(base_dir, project_id, h["replay_id"])
        except ValueError:
            continue
        for (cid, crit), it in items.items():
            want = "pass" if it["human"] else "fail"
            s = stats.setdefault(f"{cid}/{crit}", {"case_id": cid, "criterion_id": crit, "dimension": it["dimension"], "replays": [], "correct": 0, "trials": 0})
            ok = sum(v == want for v in it["verdicts"])
            s["replays"].append({"replay_id": h["replay_id"], "correct": ok, "trials": len(it["verdicts"])})
            s["correct"] += ok
            s["trials"] += len(it["verdicts"])
    for s in stats.values():
        s["rate"] = s["correct"] / s["trials"] if s["trials"] else None
    return stats


def frontier(base_dir: Path, project_id: str, *, scope: str = "audit") -> list[dict[str, Any]]:
    """Items where the judge is right in some trials and wrong in others."""
    return sorted((s for s in item_stats(base_dir, project_id, scope=scope).values() if s["rate"] is not None and 0 < s["rate"] < 1), key=lambda s: (abs(s["rate"] - 0.5), s["case_id"]))


def saturated(base_dir: Path, project_id: str, *, scope: str = "audit", min_replays: int = 3) -> list[dict[str, Any]]:
    """Items answered correctly in every trial of >= min_replays replays."""
    return [s for s in item_stats(base_dir, project_id, scope=scope).values() if len(s["replays"]) >= min_replays and s["rate"] == 1.0]


def propose(base_dir: Path, project_id: str, *, scope: str = "audit", n: int = 5) -> dict[str, Any]:
    """3-5 labelling targets: group the frontier by dimension and ask for new
    artifacts near the weakest. Writes the packet under .outer_loop/curriculum/."""
    fr = frontier(base_dir, project_id, scope=scope)
    if not fr:
        return {"status": "NO_ACTION", "reason": "no frontier items (judge is either always right or always wrong on what is labelled)"}
    by_dim: dict[str, list[dict[str, Any]]] = {}
    for s in fr:
        by_dim.setdefault(s["dimension"], []).append(s)
    ranked = sorted(by_dim.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    targets = []
    for dim, items in ranked:
        for s in items:
            if len(targets) < max(3, min(5, n)):
                targets.append({
                    "dimension": dim, "near": f"{s['case_id']}/{s['criterion_id']}", "judge_accuracy": round(s["rate"], 2),
                    "brief": f"Find or build one artifact whose {dim!r} verdict is genuinely borderline in the way {s['case_id']} is, then label it (two raters).",
                })
    packet = {"created_at": datetime.now(timezone.utc).isoformat(), "targets": targets, "frontier_items": len(fr), "dimensions": {d: len(v) for d, v in ranked}}
    name = f"{CUR_DIR}/{packet['created_at'][:10]}.json"
    git_ops.write_and_commit_outer_loop_files(_ws(base_dir, project_id), {name: git_ops.dump_json(packet)}, message=f"outer-loop: curriculum packet ({len(targets)} targets)")
    return {"status": "READY", **packet}


def graduate_saturated(base_dir: Path, project_id: str, *, scope: str = "audit", min_replays: int = 3) -> list[str]:
    """Mark saturated goldens ``suite: regression`` (kept and scored, no
    longer counted as frontier). Returns the keys marked."""
    cases = golden_labels.load_cases(base_dir, project_id, scope)
    changed, keys = {}, []
    for s in saturated(base_dir, project_id, scope=scope, min_replays=min_replays):
        case = cases[s["case_id"]]
        for e in case["golden_evaluation_result"]:
            if e["acceptance_criterion_id"] == s["criterion_id"] and e.get("suite") != "regression":
                e["suite"] = "regression"
                changed[s["case_id"]] = case
                keys.append(f"{s['case_id']}/{s['criterion_id']}")
    golden_labels._write_cases(base_dir, project_id, scope, changed, f"outer-loop: graduate {len(keys)} saturated goldens to the regression suite")
    return sorted(keys)
