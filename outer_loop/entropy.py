"""
Entropy job (Level 7 plan, Gate 2 item 6): monthly hygiene for the policy
store -- flag what has gone stale, duplicated, contradicted or harmful, and
(optionally) retire what is clearly dead.

``report`` is read-only and always safe. ``sweep(apply=True)`` retires only
the unambiguous cases through policy_lifecycle.transition(actor="system"):
expired entries, and lessons whose reviews say they hurt (disagreed > agreed
past the minimum uses). Duplicates, contradictions and stale-but-unused
lessons are *reported for the operator* -- a merge is a dream operation and a
human decision. Locked entries are never swept. A sweep that would retire
more than half the active store is refused (policy_lifecycle.guard_bulk_change).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from . import policy as policy_mod, policy_lifecycle as lc

_NEG = re.compile(r"\b(not|never|no|don'?t|doesn'?t|isn'?t|without|fails?)\b", re.I)


def _toks(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(w) > 2 and w not in {"the", "and", "for", "with", "that", "this", "when", "are", "was"}}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def report(base_dir: Path, project_id: str, *, now: Optional[datetime] = None, stale_days: int = 90, dup_threshold: float = 0.8) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    ents = [lc.normalize(e) for e in policy_mod.list_entries(Path(base_dir), project_id, scope="project") if e.get("entry_type") == "lesson"]
    live = [e for e in ents if e["status"] in ("active", "candidate")]
    out: dict[str, Any] = {"counts": {}, "expired": [], "harmful": [], "stale_unused": [], "duplicates": [], "contradictions": [], "over_cap": [], "orphan_supersedes": []}
    for e in ents:
        out["counts"][e["status"]] = out["counts"].get(e["status"], 0) + 1
    ids = {e["entry_id"] for e in ents}
    for e in live:
        if e.get("locked"):
            continue
        age = now - datetime.fromisoformat(e["created_at"]) if e.get("created_at") else timedelta(0)
        if e.get("expires_at") and now > datetime.fromisoformat(e["expires_at"]):
            out["expired"].append(e["entry_id"])
        if e["status"] == "active" and e["uses"] >= lc.settings()["min_uses"] and e["disagreed_count"] > e["agreed_count"]:
            out["harmful"].append(e["entry_id"])
        if e["status"] == "active" and e["uses"] == 0 and age > timedelta(days=stale_days):
            out["stale_unused"].append(e["entry_id"])
        if e.get("supersedes") and e["supersedes"] not in ids:
            out["orphan_supersedes"].append(e["entry_id"])
    for i, a in enumerate(live):
        for b in live[i + 1:]:
            ta, tb = _toks(f"{a['rule']} {a['when']}"), _toks(f"{b['rule']} {b['when']}")
            j = _jaccard(ta, tb)
            if j >= dup_threshold:
                out["duplicates"].append([a["entry_id"], b["entry_id"], round(j, 2)])
            elif _jaccard(_toks(a["when"]), _toks(b["when"])) >= 0.6 and bool(_NEG.search(a["rule"])) != bool(_NEG.search(b["rule"])) and _jaccard(_toks(a["rule"]), _toks(b["rule"])) >= 0.4:
                out["contradictions"].append([a["entry_id"], b["entry_id"]])
    per_dim: dict[str, int] = {}
    for e in ents:
        if e["status"] == "active":
            for d in lc._dims(e) or ["(all)"]:
                per_dim[d] = per_dim.get(d, 0) + 1
    out["per_dimension_active"] = per_dim
    out["over_cap"] = sorted(d for d, n in per_dim.items() if n > lc.settings()["max_active_per_dimension"])
    n_live = max(1, len(live))
    out["entropy"] = round((len(out["expired"]) + len(out["harmful"]) + len(out["stale_unused"]) + len(out["duplicates"]) + len(out["contradictions"])) / n_live, 3)
    return out


def sweep(base_dir: Path, project_id: str, *, apply: bool = False, now: Optional[datetime] = None) -> dict[str, Any]:
    rep = report(base_dir, project_id, now=now)
    todo = sorted(set(rep["expired"]) | set(rep["harmful"]))
    active = rep["counts"].get("active", 0)
    retire = [t for t in todo if lc.find(base_dir, project_id, t)["status"] == "active"]
    lc.guard_bulk_change(active, len(retire))
    done: list[str] = []
    if apply:
        done += [e["entry_id"] for e in lc.expire_due(base_dir, project_id, now=now) if e["status"] == "retired"]
        for t in retire:
            if lc.find(base_dir, project_id, t)["status"] == "active":
                lc.transition(base_dir, project_id, t, "retired", actor="system", reason="entropy sweep")
                done.append(t)
    return {"would_retire": retire, "retired": done, "for_operator": {k: rep[k] for k in ("duplicates", "contradictions", "stale_unused", "orphan_supersedes", "over_cap")}, "entropy": rep["entropy"]}
