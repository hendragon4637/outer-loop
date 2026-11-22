"""Fail-closed, read-only service-environment preflight for an autonomous canary.

This checks the environment of THE PROCESS RUNNING IT. Execute it under the
same systemd user, environment, PATH, and sandbox configuration as the proposed
admission/worker, not from a developer shell. It performs no job admission,
role authentication, or mutation. Never infer a PASS from an unrelated shell.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

MIN_GOAL_VERSION = (2, 1, 139)
REQUIRED_EXECUTABLES = ("claude", "bwrap", "node", "repomix")


def _swap_active(proc_swaps: Path) -> bool:
    try:
        return len(proc_swaps.read_text().splitlines()) > 1
    except OSError:
        # No evidence of zero swap is not evidence of compliance.
        return True


def _goal_version(binary: str) -> tuple[int, ...] | None:
    try:
        result = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    match = re.search(r"(?<!\d)(\d+)\.(\d+)\.(\d+)", result.stdout + result.stderr)
    return tuple(map(int, match.groups())) if match else None


def inspect(*, proc_swaps: Path = Path("/proc/swaps"),
            require_goal: bool = True) -> dict:
    """Inspect exact caller environment. A failure is actionable, never an approval."""
    errors = []
    paths = {name: shutil.which(name) for name in REQUIRED_EXECUTABLES}
    for name, path in paths.items():
        if not path:
            errors.append("MISSING_EXECUTABLE:" + name)
    if os.environ.get("OUTER_LOOP_RUNTIME_GUARDS", "observe") != "strict":
        errors.append("STRICT_RUNTIME_NOT_ENABLED")
    if os.environ.get("OUTER_LOOP_SANDBOX_DISABLED") == "1":
        errors.append("SANDBOX_DISABLED")
    if os.environ.get("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT") != "1":
        errors.append("EXECUTOR_DISABLED")
    if require_goal and os.environ.get("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1") != "1":
        errors.append("GOAL_FLAG_DISABLED")
    swap = _swap_active(proc_swaps)
    if swap:
        errors.append("SWAP_NOT_PROVEN_ZERO")
    goal_version = _goal_version(paths["claude"]) if require_goal and paths["claude"] else None
    if require_goal and paths["claude"] and (goal_version is None or goal_version < MIN_GOAL_VERSION):
        errors.append("CLAUDE_GOAL_CLI_UNVERIFIED")
    return {
        "schema_version": "outer-loop-exact-runtime-preflight.v1",
        "status": "PASS" if not errors else "BLOCKED",
        "errors": errors,
        "executables_present": {k: bool(v) for k, v in paths.items()},
        "goal_cli_version": ".".join(map(str, goal_version)) if goal_version else None,
        "swap_verified_zero": not swap,
        "scope": "caller-process-environment-only",
        "role_authentication_verified": False,
        "approval_verified": False,
        "run_admitted": False,
    }


class InfraPrecheck(RuntimeError):
    """Typed pre-admission failure. Deterministic environment faults must not consume the breaker."""
    code = "INFRA_PRECHECK"


def require_ready_for_admission() -> None:
    """Flag-gated (OUTER_LOOP_AUTONOMY_ADMISSION_PREFLIGHT=1); OFF => legacy admission."""
    if os.environ.get("OUTER_LOOP_AUTONOMY_ADMISSION_PREFLIGHT") != "1":
        return
    report = inspect(require_goal=os.environ.get("OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1") == "1")
    if report["status"] != "PASS":
        raise InfraPrecheck("INFRA_PRECHECK: " + ",".join(report["errors"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--no-goal", action="store_true")
    args = parser.parse_args(argv)
    report = inspect(require_goal=not args.no_goal)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
