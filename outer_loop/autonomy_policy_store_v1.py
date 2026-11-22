"""Resolve a project's signed Owner policy without project-specific service overrides.

Set OUTER_LOOP_AUTONOMY_POLICY_DIR once for the daemon AND the worker.
Directory layout: <dir>/<project_id>/policy.signed.json.
Legacy OUTER_LOOP_AUTONOMY_POLICY_FILE remains supported when directory mode
is not configured. No unsigned policy is accepted; Owner key stays external.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from . import autonomy_policy_v1 as pol

POLICY_DIR_ENV = "OUTER_LOOP_AUTONOMY_POLICY_DIR"
PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
MAX_BYTES = 128 * 1024


def _project(value: str) -> str:
    if not isinstance(value, str) or not PROJECT.fullmatch(value):
        raise pol.PolicyDenied("BAD_PROJECT", "unsafe project ID")
    return value


def _read_signed(path: Path) -> dict[str, Any]:
    # Fail closed if an agent swaps a directory entry for a symlink.
    if path.is_symlink() or path.parent.is_symlink():
        raise pol.PolicyDenied("POLICY_PATH_UNSAFE", "symlink in signed policy path")
    try:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise pol.PolicyDenied("NO_POLICY", "policy missing or oversized")
        raw = json.loads(path.read_text())
    except (OSError, UnicodeError, ValueError) as exc:
        raise pol.PolicyDenied("NO_POLICY", "signed policy unavailable or malformed") from exc
    if not isinstance(raw, dict):
        raise pol.PolicyDenied("NO_POLICY", "signed policy must be an object")
    return raw


def for_project(project_id: str, *, fallback: dict[str, Any] | None = None,
                directory: str | Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (signed_envelope, verified_policy), with immutable project binding.

    Directory mode *never* falls back to the legacy file, to avoid silently
    authorizing a project from stale global service configuration.
    """
    project = _project(project_id)
    folder = directory if directory is not None else os.environ.get(POLICY_DIR_ENV, "")
    if folder:
        root = Path(folder)
        if not root.is_absolute() or root.is_symlink():
            raise pol.PolicyDenied("POLICY_DIR_UNSAFE", "policy directory must be absolute and not a symlink")
        signed = _read_signed(root / project / "policy.signed.json")
        item = pol.load_verified(signed)
        pol.validate_shape(item)
        if item.get("projects") != [project]:
            raise pol.PolicyDenied("PROJECT_NOT_ALLOWED", "signed directory policy must name only this project")
        return signed, item
    if fallback is None:
        file_path = os.environ.get("OUTER_LOOP_AUTONOMY_POLICY_FILE", "")
        signed = _read_signed(Path(file_path)) if file_path else None
    else:
        signed = fallback
    item = pol.load_verified(signed)
    pol.validate_shape(item)
    if project not in (item.get("projects") or []):
        raise pol.PolicyDenied("PROJECT_NOT_ALLOWED", project)
    return signed, item
