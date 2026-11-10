"""Lane E Phase 0b: fail-closed make execution policy (pure).

run_make_target may only run targets that have a confined implementation, and
only when the bwrap sandbox is enabled and present. Split from PR #62.
"""
from __future__ import annotations

import os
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
