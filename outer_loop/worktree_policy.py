"""Lane E Phase 0a: worktree read/list denylist (pure). Split from PR #62 and hardened.

A denylist is defence in depth, not a boundary: Phase 1 must replace it with an
allowlist. Known residual gaps are listed in tests (test_known_residual_gaps).
"""
from __future__ import annotations

import fnmatch
import os
import posixpath
import stat
from pathlib import Path


class PathDenied(ValueError):
    """Stable-coded refusal; message starts with PATH_DENIED."""


_DENY_DIRS = frozenset({".git", ".ssh", ".gnupg", ".aws", ".kube", ".docker", ".config", ".terraform"})
_DENY_OUTER_LOOP = ("golden", "holdout", "hidden", "frozen_tests", "grader")
_DENY_NAMES = (".env", ".env.*", ".env~", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
               "id_ecdsa*", "*_rsa", "*_ed25519", "deploy_key*", ".netrc", ".npmrc", ".pypirc", ".git-credentials",
               "credentials", "credentials.*", "credentials-*", "secrets.json", "secrets.y*ml", "secrets.toml",
               "service-account*.json", "*.kdbx", "portal.env")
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
    """Deny on the requested path, where it really resolves (symlinks), and multiply-linked files (hardlink aliasing)."""
    if is_denied(rel):
        raise PathDenied(f"PATH_DENIED: {rel!r} is a protected location")
    try:
        real_rel = resolved.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        raise PathDenied(f"PATH_DENIED: {rel!r} resolves outside its target") from None
    if is_denied(real_rel):
        raise PathDenied(f"PATH_DENIED: {rel!r} resolves to a protected location")
    try:
        st = os.lstat(resolved)
    except OSError:
        return
    if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
        raise PathDenied(f"PATH_DENIED: {rel!r} is a hard-linked file (possible alias of a protected file)")


def filter_entries(entries: list[dict]) -> list[dict]:
    return [e for e in entries if not is_denied(e["name"])]
