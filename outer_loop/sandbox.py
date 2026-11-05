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
guarantee regardless of which profile is used.

Gate 0 additions (Level 7 plan): every unit now also gets resource
limits (MemoryMax, TasksMax, optional CPUQuota, and RuntimeMaxSec when
the caller passes a timeout), and network access can be restricted per
profile via ``OUTER_LOOP_SANDBOX_NET_<PROFILE>`` = ``open`` (default,
unchanged behaviour) | ``loopback`` (127.0.0.0/8 and ::1 only) |
``allowlist`` (loopback plus the CIDRs in ``OUTER_LOOP_SANDBOX_NET_ALLOW``)
-- implemented with systemd's IPAddressDeny/IPAddressAllow. These need a
systemd with cgroup-BPF IP filtering; they could not be exercised in this
package's own dev container (no systemd), only their generated unit
arguments are tested -- verify on the AI device with
``scenarios/scenario_21_rails.py``'s documented manual check and
``systemd-run --scope -p IPAddressDeny=any -p IPAddressAllow=localhost
curl https://example.com``. ``scrub_env()`` additionally strips
orchestrator credentials from child environments when
``OUTER_LOOP_SANDBOX_SCRUB_ENV=1``.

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
import re
import time
import uuid
from pathlib import Path
from typing import Optional, Sequence

from . import rails
from .runtime_guardrails import RuntimeGuardViolation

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


def _limit_args(timeout: Optional[float] = None) -> list[str]:
    """Resource limits applied to every unit. Generous defaults (they exist
    to stop runaway fork/memory bombs, not to tune normal builds); override
    or set to ``0``/empty to omit."""
    out: list[str] = []
    mem = os.environ.get("OUTER_LOOP_SANDBOX_MEMORY_MAX", "8G")
    tasks = os.environ.get("OUTER_LOOP_SANDBOX_TASKS_MAX", "2048")
    cpu = os.environ.get("OUTER_LOOP_SANDBOX_CPU_QUOTA", "")
    if mem and mem != "0":
        out += ["-p", f"MemoryMax={mem}"]
    if tasks and tasks != "0":
        out += ["-p", f"TasksMax={tasks}"]
    if cpu and cpu != "0":
        out += ["-p", f"CPUQuota={cpu}"]
    if timeout and timeout > 0:
        # Defense in depth behind the caller's own timeout handling: systemd
        # ends the whole scope if it outlives the deadline plus slack.
        out += ["-p", f"RuntimeMaxSec={int(timeout) + 30}"]
    return out


_CIDR_RE = re.compile(r"^[0-9a-fA-F:.]+(/\d{1,3})?$")


def _network_args(profile: str) -> list[str]:
    mode = os.environ.get(f"OUTER_LOOP_SANDBOX_NET_{profile.upper()}", "open").strip().lower()
    if mode == "open":
        return []
    if mode not in ("loopback", "allowlist"):
        raise ValueError(f"OUTER_LOOP_SANDBOX_NET_{profile.upper()} must be open|loopback|allowlist, got {mode!r}")
    allow = ["localhost"]
    if mode == "allowlist":
        for cidr in re.split(r"[\s,]+", os.environ.get("OUTER_LOOP_SANDBOX_NET_ALLOW", "")):
            if not cidr:
                continue
            if not _CIDR_RE.match(cidr):
                raise ValueError(f"OUTER_LOOP_SANDBOX_NET_ALLOW entry {cidr!r} is not an IP or CIDR")
            allow.append(cidr)
    return ["-p", "IPAddressDeny=any", "-p", "IPAddressAllow=" + " ".join(allow)]


_SECRET_NAME_RE = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|PRIVATE_KEY|CREDENTIAL)", re.I)


def scrub_env(env: Optional[dict[str, str]]) -> Optional[dict[str, str]]:
    """Opt-in (``OUTER_LOOP_SANDBOX_SCRUB_ENV=1``): drop credential-looking
    variables from a child's environment, except names listed in
    ``OUTER_LOOP_SANDBOX_ENV_ALLOW`` (comma-separated). Mitigates the
    long-lived-secrets-in-the-sandbox finding; leave it off if your agent
    needs a provider key from the inherited environment and pass that key
    through the allow-list instead."""
    if os.environ.get("OUTER_LOOP_SANDBOX_SCRUB_ENV") != "1":
        return env
    allow = {x.strip() for x in os.environ.get("OUTER_LOOP_SANDBOX_ENV_ALLOW", "").split(",") if x.strip()}
    base = env if env is not None else dict(os.environ)
    return {k: v for k, v in base.items() if k in allow or not _SECRET_NAME_RE.search(k)}


def _unit_args(
    profile: str, cwd: Path, extra_writable_paths: Sequence[Path], timeout: Optional[float] = None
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
    args += _limit_args(timeout)
    args += _network_args(profile)
    writable: list[Path] = []
    if profile == WORKTREE_WRITE:
        writable.append(cwd)
    elif profile == ARTIFACT_RUNTIME:
        writable.extend(operational_paths(cwd))
    # GRADER_READONLY: no baseline writable path at all -- only whatever
    # extra_writable_paths the caller explicitly passes.
    writable.extend(Path(p).resolve() for p in extra_writable_paths)
    for path in writable:
        # Two argv elements, not "-p ReadWritePaths=..." as one string: the
        # single-string form hands systemd-run an option argument with a
        # leading space (found in the Level 7 gap analysis; fixed here).
        args += ["-p", f"ReadWritePaths={path}"]
    return args


def _run_group(
    cmd: Sequence[str], *, cwd: Path, env, capture_output: bool, text: bool, timeout: Optional[float], check: bool
) -> subprocess.CompletedProcess:
    """subprocess.run, but a timeout terminates the whole process group
    (SIGTERM, then SIGKILL) instead of only the direct child. Raises
    subprocess.TimeoutExpired after cleanup, like subprocess.run."""
    proc = subprocess.Popen(
        list(cmd), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture_output else None,
        stderr=subprocess.PIPE if capture_output else None,
        text=text, start_new_session=True,
    )
    ctx = rails.track_child(proc)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        rails.terminate_process_group(proc)
        out, err = proc.communicate()
        raise subprocess.TimeoutExpired(list(cmd), timeout, output=out, stderr=err) from exc
    finally:
        rails.untrack_child(ctx, proc)
    result = subprocess.CompletedProcess(list(cmd), proc.returncode, out, err)
    if check:
        result.check_returncode()
    return result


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
    don't need their own branch. A timeout now terminates the whole
    process group (SIGTERM then SIGKILL) on both paths."""
    if is_available():
        full_cmd = [*_unit_args(profile, cwd, extra_writable_paths, timeout), "--", *cmd]
    else:
        full_cmd = list(cmd)
    return _run_group(full_cmd, cwd=cwd, env=env, capture_output=capture_output, text=text, timeout=timeout, check=check)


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


# Strict trust boundary: unlike the legacy systemd-run scope wrapper, this
# path NEVER falls back to a host subprocess when isolation is unavailable.
# Bubblewrap is required to support user namespaces and mount isolation.
# This intentionally has no network and does not pass project secrets.
def _strict_bwrap_command(worktree: Path, argv: Sequence[str]) -> list[str]:
    from .runtime_guardrails import RuntimeGuardViolation
    if os.environ.get("OUTER_LOOP_SANDBOX_DISABLED") == "1":
        raise RuntimeGuardViolation("STRICT_SANDBOX_DISABLED: cannot execute artifact scripts")
    # A trusted absolute binary path; never resolve from caller-controlled PATH.
    binary = "/usr/bin/bwrap"
    if not Path(binary).is_file() or not os.access(binary, os.X_OK):
        raise RuntimeGuardViolation("STRICT_SANDBOX_UNAVAILABLE: bubblewrap (bwrap) is required")
    worktree = Path(worktree).resolve(strict=True)
    if not worktree.is_dir():
        raise RuntimeGuardViolation("STRICT_SANDBOX_INVALID_WORKTREE")
    # Construct the empty filesystem and explicitly expose only system
    # executables, the single worktree, ephemeral temp, and kernel devices.
    # No /home, host /opt, GitHub token, SSH agent or host /etc is mounted.
    command = [
        binary, "--die-with-parent", "--new-session",
        "--unshare-user", "--unshare-pid", "--unshare-net",
        "--unshare-ipc", "--unshare-uts", "--unshare-cgroup",
        "--tmpfs", "/",
        "--ro-bind", "/usr", "/usr",
    ]
    # Ubuntu merged-/usr systems expose /bin, /lib and /lib64 as
    # symlinks into /usr. Preserve those absolute ELF loader paths inside
    # the empty root; skipping the symlinks makes even /usr/bin/make fail.
    # Resolve only trusted OS paths and refuse links outside /usr.
    for source in ("/bin", "/lib", "/lib64"):
        path = Path(source)
        if not path.exists():
            continue
        if path.is_symlink():
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(Path("/usr")):
                raise RuntimeGuardViolation("STRICT_SANDBOX_UNSAFE_SYSTEM_LINK")
            command.extend(["--symlink", str(resolved), source])
        else:
            command.extend(["--ro-bind", source, source])
    command.extend(["--dir", "/tmp", "--dev", "/dev", "--proc", "/proc"])
    # Create *only* the parent directories of the single writable worktree.
    for ancestor in reversed(worktree.parents):
        if str(ancestor) != "/":
            command.extend(["--dir", str(ancestor)])
    command.extend([
        "--bind", str(worktree), str(worktree),
        "--chdir", str(worktree),
        "--clearenv", "--setenv", "PATH", "/usr/bin:/bin",
        "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
        "--", *argv,
    ])
    return command


def strict_artifact_run(
    argv: Sequence[str], *, cwd: Path, timeout: float,
) -> subprocess.CompletedProcess:
    """Isolated deterministic artifact command; no inherited credentials."""
    command = _strict_bwrap_command(cwd, argv)
    return _run_group(command, cwd=Path(cwd), env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                      capture_output=True, text=True, timeout=timeout, check=False)


def strict_artifact_popen(argv: Sequence[str], *, cwd: Path) -> subprocess.Popen:
    command = _strict_bwrap_command(cwd, argv)
    return subprocess.Popen(command, cwd=Path(cwd), env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
