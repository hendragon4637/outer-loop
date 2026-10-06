"""
Per-project port allocation and validation -- the software half of the
north-star-audit firewall redesign (see the setup guide's "one-time
firewall setup" section for the other half: a static, one-time firewall
opening for this whole range, done by hand, outside outer_loop
entirely, scoped to the LAN subnet as the allowed source). outer_loop
never touches a firewall at runtime; all this module does is make sure
every project's live artifact binds to a port that opened range already
covers, so the live artifact's own start/stop lifecycle (see git_ops.
start_live_artifact/stop_live_artifact, already driven by make run/make
stop) is the only thing that actually controls when something is
reachable -- not a kernel rule outer_loop would otherwise need
privilege to flip on every audit cycle.

DEFAULT_PORT_RANGE_START/END is deliberately a process-wide constant
(overridable via env vars), not per-project config -- every project in
one outer_loop installation shares the one firewall opening, decided
once when that opening is made by hand. Override it only if the range
actually opened differs from the default; the two must always agree,
since this module has no way to confirm what's really open at the
firewall level, only to keep every project's own declared port inside
whatever range it's told to trust.

A project's assigned port lives in its own workspace/<project_id>/.env,
under OUTER_LOOP_PROJECT_PORT -- the exact same file and read path
git_ops.load_project_env already uses for every other per-project
secret/config value (untracked, never committed, invisible to every
worktree by the same git-worktree-only-carries-committed-content
mechanism -- see that function's own docstring). A project's own
Makefile/app config is expected to read $OUTER_LOOP_PROJECT_PORT (it's
injected into the same subprocess env load_project_env already builds
for make install/make run) and bind its dev server there, rather than a
port hardcoded in the project's own source.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

DEFAULT_PORT_RANGE_START = 5000
DEFAULT_PORT_RANGE_END = 5999  # inclusive

_PORT_ENV_KEY = "OUTER_LOOP_PROJECT_PORT"

# Guards the read-scan-then-write sequence in allocate_and_write_port
# below. Confirmed gap: allocate_port's scan (every project's .env) and
# the caller's later write_port_env call used to have no lock between
# them -- two concurrent init_project calls (e.g. two of the "new
# project" schedulers landing at the same moment) could both scan the
# same "taken" set and get handed the identical port. One process-wide
# lock is enough: this module only matters within a single outer_loop
# MCP server process (concurrent *CLI* invocations racing a running
# server's own allocation is a separate, far rarer case this doesn't
# cover, same as the rest of this module's process-local assumptions).
_allocation_lock = threading.Lock()


class PortRangeExhausted(Exception):
    pass


class PortOutOfRange(Exception):
    pass


def configured_range() -> range:
    start = int(os.environ.get("OUTER_LOOP_PORT_RANGE_START", DEFAULT_PORT_RANGE_START))
    end = int(os.environ.get("OUTER_LOOP_PORT_RANGE_END", DEFAULT_PORT_RANGE_END))
    return range(start, end + 1)


def validate_port(port: int) -> None:
    """Raises PortOutOfRange if port falls outside configured_range().
    Call this for any project's declared port, not just one this module
    itself allocated -- a hand-edited .env, or a project created before
    this convention existed, needs the same check before its live
    artifact is trusted to be reachable only within the firewall's
    actual opening."""
    r = configured_range()
    if port not in r:
        raise PortOutOfRange(
            f"port {port} is outside the configured range {r.start}-{r.stop - 1} -- "
            "either pick a port inside that range, or widen OUTER_LOOP_PORT_RANGE_START/"
            "OUTER_LOOP_PORT_RANGE_END to match whatever the firewall was actually opened for"
        )


def _assigned_ports(base_dir: Path) -> dict[str, int]:
    """Every project's currently-assigned port, read straight from each
    project's own .env (the same file load_project_env reads, under the
    same OUTER_LOOP_PROJECT_PORT key) -- not a separate registry file,
    so there's exactly one place a project's port can ever disagree with
    itself. Projects with no port on file yet (pre-dating this
    convention, or created with assign_port=False) are just absent, not
    zero, and so never collide with a freshly allocated one."""
    from . import git_ops  # deferred: git_ops imports this module at its
                             # own top level, so importing git_ops there
                             # would be circular; both are fully
                             # initialized by the time this function is
                             # actually called, so the deferred import
                             # resolves fine. See git_ops.allocate_
                             # project_port's call site.

    result: dict[str, int] = {}
    workspace_root = base_dir / "workspace"
    if not workspace_root.exists():
        return result
    for project_dir in workspace_root.iterdir():
        if not project_dir.is_dir():
            continue
        env = git_ops.load_project_env(base_dir, project_dir.name)
        raw = env.get(_PORT_ENV_KEY)
        if raw is not None:
            try:
                result[project_dir.name] = int(raw)
            except ValueError:
                continue
    return result


def allocate_port(base_dir: Path) -> int:
    """The next free port in configured_range(), scanning every existing
    project's own .env for what's already taken (see _assigned_ports).
    Sequential from the bottom of the range, not random -- deterministic
    and easy to eyeball against the firewall opening. Raises
    PortRangeExhausted if the whole range is already assigned; widen
    OUTER_LOOP_PORT_RANGE_START/END (and the matching firewall rule) to
    fix that -- this function won't silently wrap around or reuse a
    port that's merely unused *right now* by a stopped artifact, since
    "assigned" and "currently listening" are different questions (a
    project's port is its own for its whole lifetime, not just while
    `make run` happens to be live)."""
    taken = set(_assigned_ports(base_dir).values())
    for port in configured_range():
        if port not in taken:
            return port
    r = configured_range()
    raise PortRangeExhausted(
        f"every port in {r.start}-{r.stop - 1} is already assigned to a project -- "
        "widen OUTER_LOOP_PORT_RANGE_START/OUTER_LOOP_PORT_RANGE_END (and the matching "
        "firewall rule) to add more"
    )


def write_port_env(base_dir: Path, project_id: str, port: int) -> None:
    """Appends (or updates) OUTER_LOOP_PROJECT_PORT=<port> in a project's
    own workspace/<project_id>/.env, validating it against
    configured_range() first -- never writes an out-of-range port, even
    if a caller passes one explicitly rather than going through
    allocate_port(). Preserves every other line already in that file
    (a project may have other secrets there, same file, see
    git_ops.load_project_env); only the OUTER_LOOP_PROJECT_PORT line
    itself is replaced if it already exists."""
    validate_port(port)
    env_path = base_dir / "workspace" / project_id / ".env"
    lines = env_path.read_text().splitlines() if env_path.exists() else []
    new_line = f"{_PORT_ENV_KEY}={port}"
    replaced = False
    for i, line in enumerate(lines):
        if line.strip().startswith(f"{_PORT_ENV_KEY}="):
            lines[i] = new_line
            replaced = True
            break
    if not replaced:
        lines.append(new_line)
    env_path.write_text("\n".join(lines) + "\n")


def allocate_and_write_port(base_dir: Path, project_id: str) -> int:
    """allocate_port(base_dir) + write_port_env(base_dir, project_id,
    port), but as one atomic step under _allocation_lock -- use this
    instead of calling the two separately (git_ops.init_project does).
    Closes the race described on _allocation_lock above: without the
    lock, two threads could both call allocate_port, both see the same
    port as free (neither's write has landed yet), and both get handed
    it. Still process-local only -- see _allocation_lock's docstring."""
    with _allocation_lock:
        port = allocate_port(base_dir)
        write_port_env(base_dir, project_id, port)
        return port
