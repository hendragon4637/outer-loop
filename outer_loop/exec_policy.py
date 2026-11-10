"""Lane E Phase 0: fail-closed execution and worktree path policy (pure, no I/O side effects).

Two decisions live here so they can be unit-tested without a server:
  * which `make` targets run_make_target may run, and that they never run unconfined;
  * which worktree paths read_worktree_file / list_worktree_files must never expose.
"""
from __future__ import annotations

import fnmatch
import os
import posixpath
from pathlib import Path

# Only these targets can be confined today (strict bwrap, no network, no secrets).
# run/ready/stop spawn unconfined subprocesses in git_ops, so they are denied here.
CONFINABLE_TARGETS = frozenset({"install", "test"})
_BWRAP = "/usr/bin/bwrap"


class ExecutionDenied(ValueError):
    """Stable-coded refusal; message starts with the code."""


def sandbox_state() -> tuple[bool, str]:
    if os.environ.get("OUTER_LOOP_SANDBOX_DISABLED") == "1":
        return False, "SANDBOX_DISABLED"
    if not (Path(_BWRAP).is_file() and os.access(_BWRAP, os.X_OK)):
        return False, "SANDBOX_UNAVAILABLE"
    return True, "OK"


def require_confined_make(target: str) -> None:
    """Raise ExecutionDenied unless `make <target>` can run inside the strict sandbox."""
    if target not in CONFINABLE_TARGETS:
        raise ExecutionDenied(f"TARGET_NOT_CONFINABLE: make {target} has no confined implementation; denied")
    ok, code = sandbox_state()
    if not ok:
        raise ExecutionDenied(f"{code}: refusing to execute project code without OS confinement")


# ---- worktree read/list denylist -------------------------------------------
_DENY_DIRS = frozenset({".git", ".ssh", ".gnupg", ".aws", ".kube"})
_DENY_OUTER_LOOP = ("golden", "holdout", "hidden", "frozen_tests", "grader")
_DENY_NAMES = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*", "id_ecdsa*",
               ".netrc", ".npmrc", ".pypirc", ".git-credentials", "credentials*", "*.kdbx", "portal.env")
_ALLOW_NAMES = (".env.example", ".env.sample", ".env.template")


def is_denied(rel: str) -> bool:
    """True if a path relative to a worktree root must not be read or listed."""
    norm = posixpath.normpath(str(rel).replace("\\", "/").lstrip("/") or ".")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if ".." in parts:
        return True
    for i, p in enumerate(parts):
        low = p.lower()
        if low in _DENY_DIRS:
            return True
        if low == ".outer_loop" and i + 1 < len(parts) and parts[i + 1].lower().startswith(_DENY_OUTER_LOOP):
            return True
    if parts:
        name = parts[-1].lower()
        if name in _ALLOW_NAMES:
            return False
        if any(fnmatch.fnmatch(name, pat) for pat in _DENY_NAMES):
            return True
    return False


def check_read(root: Path, rel: str, resolved: Path) -> None:
    """Deny on the requested path AND on where it really resolves (symlink aliasing)."""
    if is_denied(rel):
        raise ExecutionDenied(f"PATH_DENIED: {rel!r} is a protected location")
    try:
        real_rel = resolved.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        raise ExecutionDenied(f"PATH_DENIED: {rel!r} resolves outside its target") from None
    if is_denied(real_rel):
        raise ExecutionDenied(f"PATH_DENIED: {rel!r} resolves to a protected location")


def filter_entries(entries: list[dict]) -> list[dict]:
    return [e for e in entries if not is_denied(e["name"])]
