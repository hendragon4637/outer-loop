"""
OS-level (systemd-run) confinement for the handful of subprocess calls
outer_loop's own process makes against content it doesn't fully trust:
a project's own Makefile targets (install/run/ready/stop/test --
authored by whatever coding harness built that project, not by
outer_loop) and promptfoo's own eval invocation (which itself spawns a
coding-agent SDK per agent-rubric assertion -- see
evaluation_runner.py's module docstring). See the sandboxing discussion
this shipped from: config-level tool permissions (opencode's own
`permission` object) stop a well-behaved agent's structured edit tool
from touching the wrong path, but do nothing about a permitted shell
command writing somewhere it shouldn't via redirection -- that gap is
what this module exists to close, at the OS/namespace level, where it
can't be routed around by any command the sandboxed process runs.

Three profiles, not one, because "outer_loop ran a subprocess against a
worktree" covers three genuinely different trust boundaries:

  - WORKTREE_WRITE: full read/write confined to the worktree (and
    nothing else on this machine) -- for `make install`/`make test`,
    and for an unattended inner-loop coding harness. The whole point of
    these is to let a project's own build/run/edit step do whatever it
    needs inside its own tree; the boundary this module adds is purely
    "nowhere else", not "not this either".
  - ARTIFACT_RUNTIME: the worktree's source is read-only; only the
    paths a project's own .gitignore already marks as disposable
    operational state (its own db/log/upload dirs -- see
    operational_paths() below) are writable -- for `make run`/`ready`/
    `stop`, i.e. the artifact server process itself. It's allowed to
    persist its own runtime state, never to rewrite its own source.
  - GRADER_READONLY: everything under the worktree is read-only, no
    exceptions -- for promptfoo's eval invocation, whose job is to
    grade the artifact by exercising it over its own interface (a live
    port, its CLI), never by touching its files directly (see
    evaluate()/_evaluate_live_artifact_criteria in nodes.py). Any
    scratch space it genuinely needs (promptfoo's own `-o` result file,
    for instance) is passed in explicitly via `extra_writable_paths`
    and lives outside the worktree entirely, never inside it.

Every profile denies write access anywhere outside its allowed paths
unconditionally, including other projects' worktrees and the rest of
this machine -- that's the one property this module exists to
guarantee regardless of which profile is used. It does not restrict
network access at all; that's a separate, un-addressed concern (the
GRADER_READONLY profile in particular still needs to reach a live
artifact over localhost -- see ARTIFACT_RUNTIME's own docstring note).

Nesting note: a process already running under GRADER_READONLY that
itself shells out to `make run` (e.g. an eval-plan-compiling harness
investigating a criterion by bringing the artifact up itself) inherits
that read-only restriction for the nested call too -- systemd-run
scopes don't currently get un-nested here. That's a known, deliberate
simplification, not a solved case: if eval-plan compilation routinely
needs to start a real live instance itself, it needs a caller that
requests ARTIFACT_RUNTIME for that specific nested call rather than
trying to escalate out of its own parent scope.

Implementation: `systemd-run --scope --collect` transient units, with
`ProtectSystem=strict` (read-only by default) plus explicit
`ReadWritePaths` for whatever the profile allows, `ProtectHome=yes`,
`PrivateTmp=yes`, and `NoNewPrivileges=yes`. Chosen over bubblewrap
because it needs nothing installed beyond what's already on a normal
systemd machine; swap SANDBOX_BACKEND / _systemd_run_prefix() for a
bwrap-based equivalent if this ever needs to run somewhere without
systemd.

Availability: a missing `systemd-run` binary, or one that can't reach
a running systemd/dbus (common inside a lightweight container -- this
module's own dev/test environment is exactly such a case), makes
every function here fall back to a plain, unsandboxed subprocess call
rather than failing outright. This is new, additive confinement
layered onto calls that already worked without it; a box without a
usable systemd shouldn't be unable to run outer_loop at all over this
-- but it also means the confinement this module promises is only
actually enforced where `is_available()` is True, which callers can
check explicitly if they need to know (see mcp_server.py's
`sandbox_status` tool). Set `OUTER_LOOP_SANDBOX_DISABLED=1` to force
the fallback path even where systemd-run would otherwise work (useful
for local dev against a real systemd machine without wanting the
namespace overhead).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Optional, Sequence

WORKTREE_WRITE = "worktree_write"
ARTIFACT_RUNTIME = "artifact_runtime"
GRADER_READONLY = "grader_readonly"
_PROFILES = frozenset({WORKTREE_WRITE, ARTIFACT_RUNTIME, GRADER_READONLY})

_DISABLE_ENV = "OUTER_LOOP_SANDBOX_DISABLED"
_USER_SCOPE_ENV = "OUTER_LOOP_SANDBOX_USER_SCOPE"  # set to "1" to use `--user` units

_availability_cache: Optional[bool] = None


def is_available() -> bool:
    """Whether this process can actually hand off to a working
    systemd-run -- cached after the first real check (a subprocess
    call, not free) since this doesn't change mid-process. A missing
    binary or an unreachable systemd/dbus (the "Failed to connect to
    bus" / "not been booted with systemd as init system" failures a
    plain container gives) both count as unavailable, same as an
    explicit OUTER_LOOP_SANDBOX_DISABLED=1."""
    global _availability_cache
    if _availability_cache is not None:
        return _availability_cache
    if os.environ.get(_DISABLE_ENV) == "1":
        _availability_cache = False
        return False
    if shutil.which("systemd-run") is None:
        _availability_cache = False
        return False
    probe = subprocess.run(
        [*_systemd_run_prefix(), "--scope", "--collect", "true"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    _availability_cache = probe.returncode == 0
    return _availability_cache


def operational_paths(worktree_path: Path) -> list[Path]:
    """Top-level entries from this worktree's own .gitignore, resolved
    to absolute paths under worktree_path -- the writable carve-out for
    ARTIFACT_RUNTIME. Deliberately reads the worktree's *own* .gitignore
    (as committed by whatever coding harness built this project), not
    any outer_loop-level convention: outer_loop's seed .gitignore only
    ever excludes the project's own .env (see git_ops.init_project),
    and a project's actual operational state -- its db, its uploads,
    whatever it needs to persist across restarts -- is something only
    that project's own build authors, and only ever names in its own
    .gitignore, the same way any ordinary repo would. Deliberately
    shallow: only literal top-level names/dirs, no glob expansion or
    negation handling -- good enough to catch the common
    `data/`, `*.db`, `.env.local`-shaped entries without reimplementing
    git's own gitignore matcher; a pattern this misses just doesn't get
    carved out, which fails toward *more* restrictive, not less."""
    gitignore = worktree_path / ".gitignore"
    if not gitignore.exists():
        return []
    paths: list[Path] = []
    for line in gitignore.read_text().splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#") or entry.startswith("!"):
            continue
        # Strip anchoring/trailing slashes and any glob suffix -- take
        # the leading literal path segment only (see docstring: this is
        # intentionally not a full gitignore matcher).
        entry = entry.lstrip("/").rstrip("/")
        head = entry.split("/", 1)[0].split("*", 1)[0].strip()
        if not head or head == ".env":  # .env is workspace-level, not this worktree's to carve out
            continue
        candidate = (worktree_path / head).resolve()
        try:
            candidate.relative_to(worktree_path.resolve())
        except ValueError:
            continue  # a pattern that somehow resolved outside the worktree -- ignore, don't widen scope
        paths.append(candidate)
    return paths


def _systemd_run_prefix() -> list[str]:
    return ["systemd-run", "--user"] if os.environ.get(_USER_SCOPE_ENV) == "1" else ["systemd-run"]


def _unit_args(
    profile: str, cwd: Path, extra_writable_paths: Sequence[Path]
) -> list[str]:
    if profile not in _PROFILES:
        raise ValueError(f"profile must be one of {sorted(_PROFILES)}, got {profile!r}")
    cwd = cwd.resolve()
    args = [
        *_systemd_run_prefix(),
        "--scope",
        "--collect",
        "--quiet",
        f"--unit=outer-loop-{uuid.uuid4().hex[:12]}",
        "-p", "ProtectSystem=strict",
        "-p", "ProtectHome=yes",
        "-p", "PrivateTmp=yes",
        "-p", "NoNewPrivileges=yes",
        "--property=WorkingDirectory=" + str(cwd),
    ]
    writable: list[Path] = []
    if profile == WORKTREE_WRITE:
        writable.append(cwd)
    elif profile == ARTIFACT_RUNTIME:
        writable.extend(operational_paths(cwd))
    # GRADER_READONLY: no baseline writable path at all -- only whatever
    # extra_writable_paths the caller explicitly passes.
    writable.extend(Path(p).resolve() for p in extra_writable_paths)
    for path in writable:
        args.append(f"-p ReadWritePaths={path}")
    return args


def sandboxed_run(
    cmd: Sequence[str],
    *,
    cwd: Path,
    profile: str,
    env: Optional[dict[str, str]] = None,
    extra_writable_paths: Sequence[Path] = (),
    capture_output: bool = True,
    text: bool = True,
    timeout: Optional[float] = None,
    check: bool = False,
) -> subprocess.CompletedProcess:
    """subprocess.run, sandboxed per `profile` when systemd-run is
    actually usable (see is_available()), a plain unsandboxed
    subprocess.run otherwise -- same call shape either way, so callers
    don't need their own branch."""
    if is_available():
        full_cmd = [*_unit_args(profile, cwd, extra_writable_paths), "--", *cmd]
        return subprocess.run(
            full_cmd, cwd=cwd, env=env, capture_output=capture_output, text=text, timeout=timeout, check=check, stdin=subprocess.DEVNULL
        )
    return subprocess.run(
        list(cmd), cwd=cwd, env=env, capture_output=capture_output, text=text, timeout=timeout, check=check, stdin=subprocess.DEVNULL
    )


def sandboxed_popen(
    cmd: Sequence[str],
    *,
    cwd: Path,
    profile: str,
    env: Optional[dict[str, str]] = None,
    extra_writable_paths: Sequence[Path] = (),
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session: bool = True,
) -> subprocess.Popen:
    """subprocess.Popen, sandboxed per `profile` -- same fallback rule
    as sandboxed_run. `--scope` already runs the target in its own
    cgroup/process group, so start_new_session isn't needed for the
    sandboxed path's own teardown, but is kept true by default so a
    caller's existing os.killpg-based stop logic (see
    git_ops.stop_live_artifact) still works unmodified against the
    fallback (unsandboxed) path too."""
    if is_available():
        full_cmd = [*_unit_args(profile, cwd, extra_writable_paths), "--", *cmd]
        return subprocess.Popen(full_cmd, cwd=cwd, env=env, stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL)
    return subprocess.Popen(
        list(cmd), cwd=cwd, env=env, stdout=stdout, stderr=stderr, start_new_session=start_new_session, stdin=subprocess.DEVNULL
    )
