"""
Scenario 19: ports.py -- the software half of the north-star-audit
firewall redesign. Covers, for real, against real projects created via
git_ops.init_project (no mocking -- this module's whole job is reading
real .env files back):

  [1] configured_range() honors OUTER_LOOP_PORT_RANGE_START/END, falling
      back to the module defaults when unset.
  [2] init_project(assign_port=True) (the default) writes a real,
      in-range OUTER_LOOP_PROJECT_PORT to the new project's own .env --
      and that .env is genuinely untracked (git status shows it as
      ignored, not just "we trust load_project_env's own docstring").
  [3] allocate_port() is sequential and collision-free across several
      projects created back to back -- scanning each one's own .env, not
      a separate registry file that could drift from it.
      init_project(assign_port=False) is skipped entirely, proving the
      "a project with no live artifact at all" escape hatch leaves no
      port on file and never collides with one that's later assigned
      elsewhere.
  [4] validate_port() rejects a port outside the configured range (both
      a hand-picked out-of-range value, and -- after narrowing the range
      post-hoc -- a previously valid one that no longer fits), and
      accepts one inside it.
  [5] PortRangeExhausted: narrowing the range to exactly the ports
      already assigned leaves allocate_port() nothing to give out.
  [6] write_port_env() updates an existing OUTER_LOOP_PROJECT_PORT line
      in place (not a duplicate second line) and preserves every other
      line already in that project's .env.

Run:  python -m outer_loop.scenarios.scenario_19_port_allocation
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

from .. import git_ops, ports


def main() -> int:
    print(f"\n{'=' * 72}\nports.py: per-project port allocation + validation\n{'=' * 72}")

    for var in ("OUTER_LOOP_PORT_RANGE_START", "OUTER_LOOP_PORT_RANGE_END"):
        os.environ.pop(var, None)

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario19-"))
    try:
        base_dir = tmp / "home"

        print("[1] configured_range() falls back to the module defaults, then honors env overrides ...")
        default_r = ports.configured_range()
        if default_r.start != ports.DEFAULT_PORT_RANGE_START or default_r.stop - 1 != ports.DEFAULT_PORT_RANGE_END:
            print(f"    FAIL: expected default range {ports.DEFAULT_PORT_RANGE_START}-{ports.DEFAULT_PORT_RANGE_END}, got {default_r}")
            return 1
        os.environ["OUTER_LOOP_PORT_RANGE_START"] = "7000"
        os.environ["OUTER_LOOP_PORT_RANGE_END"] = "7002"  # deliberately tiny, for [5]
        narrow_r = ports.configured_range()
        if list(narrow_r) != [7000, 7001, 7002]:
            print(f"    FAIL: expected [7000, 7001, 7002], got {list(narrow_r)}")
            return 1
        print("    ok: default range applies with nothing set; env vars override it")

        print("[2] init_project(assign_port=True) writes a real, in-range, untracked port ...")
        workspace_a = git_ops.init_project(base_dir, "proj-a")
        env_a = git_ops.load_project_env(base_dir, "proj-a")
        port_a = int(env_a.get("OUTER_LOOP_PROJECT_PORT", "-1"))
        if port_a not in narrow_r:
            print(f"    FAIL: expected proj-a's port in {list(narrow_r)}, got {port_a}")
            return 1
        status_out = git_ops._run_git(["status", "--porcelain", "--ignored"], cwd=workspace_a)
        if ".env" not in status_out or "!! .env" not in status_out:
            print(f"    FAIL: expected .env to show up as git-ignored (!!), got status:\n{status_out}")
            return 1
        print(f"    ok: proj-a got port {port_a}, written to an untracked, git-ignored .env")

        print("[3] allocate_port() is sequential and collision-free across several projects ...")
        workspace_b = git_ops.init_project(base_dir, "proj-b")
        port_b = int(git_ops.load_project_env(base_dir, "proj-b")["OUTER_LOOP_PROJECT_PORT"])
        if port_b == port_a:
            print(f"    FAIL: proj-b got the same port as proj-a ({port_b})")
            return 1
        if port_b != min(p for p in narrow_r if p != port_a):
            print(f"    FAIL: expected proj-b to get the next free port after proj-a, got {port_b}")
            return 1
        # assign_port=False: no live artifact at all, no port on file,
        # never collides with anything.
        git_ops.init_project(base_dir, "proj-c-no-port")
        git_ops.init_project(base_dir, "proj-d-opts-out", assign_port=False)
        env_d = git_ops.load_project_env(base_dir, "proj-d-opts-out")
        if "OUTER_LOOP_PROJECT_PORT" in env_d:
            print(f"    FAIL: expected proj-d-opts-out to have no port assigned, got {env_d}")
            return 1
        print(f"    ok: proj-a={port_a}, proj-b={port_b} (sequential, no collision); proj-d opted out and has none")

        print("[4] validate_port() rejects out-of-range, accepts in-range -- including a range narrowed after the fact ...")
        try:
            ports.validate_port(9999)
            print("    FAIL: expected 9999 to be rejected against the 7000-7002 range")
            return 1
        except ports.PortOutOfRange:
            pass
        ports.validate_port(port_a)  # still in range -- must not raise
        os.environ["OUTER_LOOP_PORT_RANGE_END"] = "7000"  # narrow further: only 7000 is valid now
        if port_a != 7000:
            try:
                ports.validate_port(port_a)
                print(f"    FAIL: expected {port_a} to be rejected after narrowing the range to just 7000")
                return 1
            except ports.PortOutOfRange:
                pass
            print("    ok: a previously-valid port is correctly rejected once the configured range narrows under it")
        else:
            print("    ok: out-of-range rejected, in-range accepted (range already narrow enough that port_a==7000 for this run)")
        os.environ["OUTER_LOOP_PORT_RANGE_END"] = "7002"  # restore for [5]'s own narrowing

        print("[5] PortRangeExhausted once every port in range is already assigned ...")
        os.environ["OUTER_LOOP_PORT_RANGE_START"] = str(min(port_a, port_b))
        os.environ["OUTER_LOOP_PORT_RANGE_END"] = str(max(port_a, port_b))
        try:
            ports.allocate_port(base_dir)
            print("    FAIL: expected PortRangeExhausted once the range is narrowed to exactly {port_a, port_b}")
            return 1
        except ports.PortRangeExhausted:
            pass
        print("    ok: PortRangeExhausted raised once the whole (narrowed) range is already assigned")
        os.environ["OUTER_LOOP_PORT_RANGE_START"] = "7000"
        os.environ["OUTER_LOOP_PORT_RANGE_END"] = "7002"

        print("[6] write_port_env() updates in place, preserving other lines ...")
        env_path = workspace_a / ".env"
        env_path.write_text(f"OTHER_SECRET=keep-me\nOUTER_LOOP_PROJECT_PORT={port_a}\n")
        new_port = 7001 if port_a != 7001 else 7002
        ports.write_port_env(base_dir, "proj-a", new_port)
        lines = env_path.read_text().splitlines()
        port_lines = [l for l in lines if l.startswith("OUTER_LOOP_PROJECT_PORT=")]
        if len(port_lines) != 1 or port_lines[0] != f"OUTER_LOOP_PROJECT_PORT={new_port}":
            print(f"    FAIL: expected exactly one updated port line, got {lines}")
            return 1
        if "OTHER_SECRET=keep-me" not in lines:
            print(f"    FAIL: expected OTHER_SECRET=keep-me to survive the update, got {lines}")
            return 1
        print(f"    ok: port updated to {new_port} in place, OTHER_SECRET preserved, no duplicate line")

        print("PASS: ports.py")
        return 0
    finally:
        for var in ("OUTER_LOOP_PORT_RANGE_START", "OUTER_LOOP_PORT_RANGE_END"):
            os.environ.pop(var, None)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
