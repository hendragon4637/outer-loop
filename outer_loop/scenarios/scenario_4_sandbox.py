"""
Scenario 4: sandbox.py's own plumbing -- profile validation, .gitignore
-> operational_paths() parsing, and the unsandboxed-fallback path
(exercised for real here, since this scenario's own dev/CI container has
no reachable systemd -- see sandbox.is_available()'s own docstring for
why that's the expected, handled case, not a test-environment quirk to
work around). Deliberately does not attempt to prove real systemd-run
enforcement -- that needs an actual systemd machine (the AI device this
ships to, not this container) and is out of scope for a scenario that
runs anywhere. What it does prove: is_available() correctly reports
False here rather than crashing or hanging, and sandboxed_run/
sandboxed_popen both still actually run the command via the plain-
subprocess fallback when it does.

Run:  python -m outer_loop.scenarios.scenario_4_sandbox
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from .. import sandbox


def main() -> int:
    print(f"\n{'=' * 72}\nSandbox plumbing (profile validation, gitignore parsing, fallback)\n{'=' * 72}")
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario4-"))
    try:
        print("[1] bad profile is rejected ...")
        try:
            sandbox._unit_args("not-a-real-profile", tmp, [])
            print("    FAIL: expected ValueError for an unknown profile")
            return 1
        except ValueError:
            print("    ok: unknown profile raises ValueError")

        print("[2] operational_paths() reads this worktree's own .gitignore ...")
        (tmp / ".gitignore").write_text(
            "# comment, ignored\n"
            ".env\n"  # workspace-level -- must NOT be carved out here
            "data/\n"
            "*.log\n"  # glob-only entry -- head resolves empty, must be skipped
            "uploads/\n"
        )
        (tmp / "data").mkdir()
        (tmp / "uploads").mkdir()
        paths = {p.name for p in sandbox.operational_paths(tmp)}
        expected = {"data", "uploads"}
        if paths != expected:
            print(f"    FAIL: expected {expected}, got {paths}")
            return 1
        print(f"    ok: {sorted(paths)} carved out, .env and the bare glob correctly excluded")

        print("[3] is_available() reports False in this container (no reachable systemd) ...")
        sandbox._availability_cache = None
        available = sandbox.is_available()
        print(f"    is_available() -> {available} (expected False in this dev/CI container)")
        if available:
            print("    NOTE: this container unexpectedly has a working systemd-run -- "
                  "the fallback-path assertions below are skipped since they'd otherwise "
                  "actually invoke systemd-run.")
            print("PASS: sandbox plumbing (partial -- ran against a live systemd)")
            return 0

        print("[4] sandboxed_run falls back to a plain subprocess and still runs the command ...")
        result = sandbox.sandboxed_run(["echo", "hello-from-fallback"], cwd=tmp, profile=sandbox.WORKTREE_WRITE)
        if result.returncode != 0 or "hello-from-fallback" not in result.stdout:
            print(f"    FAIL: unexpected result {result!r}")
            return 1
        print("    ok: fallback subprocess.run executed the real command")

        print("[5] sandboxed_popen falls back the same way ...")
        proc = sandbox.sandboxed_popen(
            ["true"], cwd=tmp, profile=sandbox.ARTIFACT_RUNTIME, stdout=None, stderr=None
        )
        proc.wait(timeout=5)
        if proc.returncode != 0:
            print(f"    FAIL: expected exit 0, got {proc.returncode}")
            return 1
        print("    ok: fallback Popen executed the real command")

        print("PASS: sandbox plumbing")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
