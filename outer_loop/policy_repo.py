"""
The reserved ``_policy`` project: git-backed home for everything that is
*about* judging rather than *part of* one project -- judge prompts, global
policy entries, the dream pipeline's branches (Level 7 plan, Gates 1-2).

It is an ordinary outer_loop project (same git repo, same
write_and_commit_outer_loop_files writer, same read-only tamper guard) with
two differences: it never gets a live-artifact port, and the schedulers
must never pick it for runs or audits (``rails.RESERVED_PROJECTS``).
Everything stays in git, so history, diff and rollback are free.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from . import git_ops, rails

POLICY_PROJECT = "_policy"
assert POLICY_PROJECT in rails.RESERVED_PROJECTS


def workspace(base_dir: Path) -> Path:
    return Path(base_dir) / "workspace" / POLICY_PROJECT


def ensure(base_dir: Path) -> Path:
    """Create ``_policy`` on first use (no port); idempotent."""
    base_dir = Path(base_dir)
    ws = workspace(base_dir)
    if not ws.exists():
        try:
            git_ops.init_project(base_dir, POLICY_PROJECT, assign_port=False)
        except git_ops.ProjectAlreadyExists:
            pass
    return ws


def write(base_dir: Path, files: dict[str, str | bytes], message: str) -> str:
    """Commit files (paths relative to ``.outer_loop/``) to ``_policy``."""
    ws = ensure(base_dir)
    return git_ops.write_and_commit_outer_loop_files(ws, files, message=message)


def read(base_dir: Path, rel: str) -> Optional[str]:
    p = workspace(base_dir) / git_ops.OUTER_LOOP_DIR / rel
    return p.read_text() if p.is_file() else None


def read_json(base_dir: Path, rel: str, default=None):
    raw = read(base_dir, rel)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def list_dir(base_dir: Path, rel: str) -> list[str]:
    d = workspace(base_dir) / git_ops.OUTER_LOOP_DIR / rel
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []
