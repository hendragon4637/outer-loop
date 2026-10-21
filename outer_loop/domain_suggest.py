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


# Subject and risk domains. Kept apart from KEYWORDS so `suggested` (one primary artifact
# domain) behaves as before; these feed `suggested_all`, the multi-domain proposal.
EXTRA_KEYWORDS: dict[str, tuple[str, ...]] = {
    "gaming": ("game", "puzzle", "sudoku", "nonogram", "rpg", "arcade", "level", "player", "race"),
    "finance": ("budget", "expense", "debt", "net worth", "invest", "portfolio", "loan", "lending", "subscription", "price", "money", "payoff", "currency", "financial", "savings"),
    "health": ("medication", "health", "sleep", "nutrition", "workout", "mood", "fitness", "symptom", "energy"),
    "security": ("password", "vault", "encrypt", "secret", "credential", "privacy"),
    "learning": ("spaced repetition", "flashcard", "exam", "course", "study", "learning", "practice", "quiz", "skill"),
    "dev-tools": ("regex", "api request", "snippet", "json", "diff", "developer", "changelog"),
    "planning-time": ("planner", "schedule", "timezone", "calendar", "time blocking", "recurring", "countdown", "rotation", "deadline"),
}
# every generated project is a code repository, so it is always proposed with `code`
ALWAYS = ("code",)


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
        extra_kw = {**EXTRA_KEYWORDS, **{d: tuple(dict.fromkeys(EXTRA_KEYWORDS.get(d, ()) + ks)) for d, ks in lc.domain_keywords(base_dir).items()}}
        extra = {d: sorted(k for k in kws if re.search(r"\b" + re.escape(k), text)) for d, kws in extra_kw.items()}
        extra = {d: h for d, h in extra.items() if h}
        primary = winners[0] if len(winners) == 1 else None
        all_tags: list[str] = [primary] if primary else list(winners)
        all_tags += [d for d, _ in sorted(extra.items(), key=lambda kv: -len(kv[1])) if d not in all_tags]
        all_tags += [d for d in ALWAYS if d not in all_tags]
        out[pid] = {
            "current": lc.project_domain(base_dir, pid), "current_domains": lc.project_domains(base_dir, pid), "suggested": primary,
            "ambiguous": winners if len(winners) > 1 else [], "suggested_all": all_tags[:lc.MAX_DOMAINS],
            "hits": {d: h for d, h in hits.items() if h}, "extra_hits": extra,
        }
    return out


def _as_list(dom: Any) -> list[str]:
    return [dom] if isinstance(dom, str) else list(dom or [])


def apply(base_dir: Path, mapping: dict[str, Any]) -> dict[str, Any]:
    """Tag projects from {project_id: domain | [domains]} (the first is primary). All entries
    are validated before any is written; a project already carrying the same tags is skipped,
    so a retry after a timeout does not redo finished work."""
    base_dir = Path(base_dir)
    plan: dict[str, list[str]] = {}
    for pid, dom in mapping.items():
        tags = [lc.check_domain(d) for d in _as_list(dom)]
        if not tags or len(set(tags)) > lc.MAX_DOMAINS:
            raise lc.PolicyViolation("BAD_DOMAIN", f"{pid}: give 1 to {lc.MAX_DOMAINS} domains")
        if not (base_dir / "workspace" / pid).exists():
            raise FileNotFoundError(f"no such project: {pid}")
        plan[pid] = list(dict.fromkeys(tags))
    done = skipped = 0
    for pid, tags in plan.items():
        if lc.project_domains(base_dir, pid) == tags:
            skipped += 1
            continue
        lc.set_project_domains(base_dir, pid, tags)
        done += 1
    return {"tagged": done, "unchanged": skipped}
