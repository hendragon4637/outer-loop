"""
Human-only controls exposed over MCP, with a trail.

The owner asked that Claude Desktop be able to do everything the CLI can. A control that
only a human could reach (approve a dream, activate or retire a lesson, unfreeze, change the
judge prompt) is the control that keeps the judge honest, so exposing it needs two things:

  * the caller says a person confirmed it in this conversation (``human_confirmed=true``) and
    names that person (``approved_by``); machine-sounding names are refused;
  * every attempt, allowed or refused, is appended to ``<base>/.rails/human_actions.jsonl``
    as ``via: mcp``, and the weekly digest lists them.

This is a record and a speed bump, not a lock: a Desktop session that lies about the
confirmation can still use the tool. The log is what makes that visible afterwards.
Switch the whole surface off with OUTER_LOOP_MCP_HUMAN_CONTROLS=0 (the CLI still works).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from . import flags

LOG = "human_actions.jsonl"
MACHINE_NAMES = {"", "dream", "system", "gate", "claude", "desktop-auto", "assistant", "ai", "agent", "bot", "user", "owner", "human", "me"}


def _path(base_dir: Path) -> Path:
    d = Path(base_dir) / ".rails"
    d.mkdir(parents=True, exist_ok=True)
    return d / LOG


def _append(base_dir: Path, row: dict[str, Any]) -> None:
    with _path(base_dir).open("a") as fh:
        fh.write(json.dumps(row) + "\n")


def require(base_dir: Path, tool: str, *, human_confirmed: bool, approved_by: str, detail: str = "") -> dict[str, Any]:
    """Raise ValueError (stable code first) unless the call is confirmed by a named person.
    Always logs the attempt."""
    row = {"at": datetime.now(timezone.utc).isoformat(), "tool": tool, "via": "mcp", "approved_by": (approved_by or "").strip(), "detail": detail[:300]}
    name = row["approved_by"]
    if not flags.enabled("OUTER_LOOP_MCP_HUMAN_CONTROLS"):
        _append(base_dir, {**row, "ok": False, "why": "MCP_HUMAN_CONTROLS_OFF"})
        raise ValueError("MCP_HUMAN_CONTROLS_OFF: human-only controls are not available over MCP (OUTER_LOOP_MCP_HUMAN_CONTROLS=0); use the CLI")
    if human_confirmed is not True:
        _append(base_dir, {**row, "ok": False, "why": "NEEDS_HUMAN_CONFIRMATION"})
        raise ValueError(f"NEEDS_HUMAN_CONFIRMATION: {tool} is a human decision; ask the person, and pass human_confirmed=true only after they said yes in this conversation")
    if name.lower() in MACHINE_NAMES or len(name) < 2:
        _append(base_dir, {**row, "ok": False, "why": "NEEDS_HUMAN_NAME"})
        raise ValueError(f"NEEDS_HUMAN_NAME: {tool} needs approved_by = the person's own name (got {name!r})")
    _append(base_dir, {**row, "ok": True})
    return row


def recent(base_dir: Path, days: int = 14) -> list[dict[str, Any]]:
    p = _path(base_dir)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    out = []
    for line in p.read_text().splitlines() if p.is_file() else []:
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("at", "") >= cutoff:
            out.append(r)
    return out


def note(base_dir: Path, tool: str, detail: str = "", approved_by: str = "") -> None:
    """Log a control that needs no extra confirmation but should be visible: a freeze (safe
    direction) or an activation the person already confirmed in an interview read-back."""
    _append(base_dir, {"at": datetime.now(timezone.utc).isoformat(), "tool": tool, "via": "mcp", "approved_by": (approved_by or "").strip(), "ok": True, "detail": detail[:300]})
