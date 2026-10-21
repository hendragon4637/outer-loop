"""
Suggest an artifact domain for each project, from its id and north star text, so the
operator can confirm tags in one pass instead of typing 60+ of them.

Global lessons only reach projects tagged with their domain, so an untagged project
learns nothing from the calibration work. This is a keyword heuristic, not a
classifier: it prints its hits so the choice can be checked, and it never writes a
tag by itself (``apply`` does, from a file the operator reviewed).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional

from . import git_ops, policy_lifecycle as lc

KEYWORDS: dict[str, tuple[str, ...]] = {
    "web-ui": ("web app", "webapp", "frontend", "front-end", "ui", "ux", "interface", "screen", "responsive", "game", "puzzle", "tracker", "planner", "timer", "page", "form", "theme", "dark mode"),
    "data-dashboard": ("dashboard", "chart", "analytics", "report", "metrics", "visuali", "graph", "usage", "portfolio", "net worth", "budget"),
    "docs": ("document", "resume", "notes", "writing", "markdown", "journal", "memo", "article", "essay", "template"),
    "research-brief": ("research", "brief", "literature", "sources", "citation", "survey of", "analysis of"),
    "video": ("video", "clip", "footage", "animation", "motion"),
    "audio": ("audio", "podcast", "music", "sound", "voice", "transcript"),
    "company-ops": ("ledger", "invoice", "payroll", "cash flow", "company", "agency", "client billing"),
}


def _text(base_dir: Path, project_id: str) -> str:
    ws = Path(base_dir) / "workspace" / project_id
    parts = [project_id.replace("-", " ")]
    p = ws / git_ops.OUTER_LOOP_DIR / "north_star.json"
    if p.is_file():
        try:
            parts.append(json.dumps(json.loads(p.read_text())))
        except json.JSONDecodeError:
            pass
    return " ".join(parts).lower()


def suggest(base_dir: Path, project_ids: Optional[list[str]] = None) -> dict[str, Any]:
    base_dir = Path(base_dir)
    ids = project_ids or sorted(p.name for p in (base_dir / "workspace").iterdir() if p.is_dir())
    out: dict[str, Any] = {}
    for pid in ids:
        if lc.is_calibration(pid) or pid.startswith("_"):
            continue
        text = _text(base_dir, pid)
        hits = {d: sorted(k for k in kws if re.search(r"\b" + re.escape(k), text)) for d, kws in KEYWORDS.items()}
        score = {d: len(h) for d, h in hits.items()}
        best = max(score.values())
        winners = [d for d, n in score.items() if n == best and n > 0]
        out[pid] = {
            "current": lc.project_domain(base_dir, pid), "suggested": winners[0] if len(winners) == 1 else None,
            "ambiguous": winners if len(winners) > 1 else [], "hits": {d: h for d, h in hits.items() if h},
        }
    return out


def apply(base_dir: Path, mapping: dict[str, str]) -> dict[str, Any]:
    """Tag projects from {project_id: domain}. All entries are validated before any is written."""
    base_dir = Path(base_dir)
    for pid, dom in mapping.items():
        lc.check_domain(dom)
        if not (base_dir / "workspace" / pid).exists():
            raise FileNotFoundError(f"no such project: {pid}")
    for pid, dom in mapping.items():
        lc.set_project_domain(base_dir, pid, dom)
    return {"tagged": len(mapping)}
