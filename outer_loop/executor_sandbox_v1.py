"""Run the Executor's `claude -p` inside a bubblewrap sandbox (flag OUTER_LOOP_EXECUTOR_SANDBOX=1).

Threat: the Executor shares the worker's OS user. Without isolation it can read `.env` (MCP bearer/reviewer
tokens), owner signing keys, ~/.ssh, systemd units, the global ~/.claude.json (MCP servers such as a root-capable
shell), and the worker's /proc/<pid>/environ. Isolation here is by omission: only what the Executor needs is mounted.

Visible to the Executor: system dirs read-only; the node/claude install read-only; ITS OWN Claude credential file
(it cannot call the API without it); the single run worktree read-write; the shared project .git read-write with
hooks/ and config read-only (no hook or core.* injection into later host git operations); a private tmpfs HOME;
a private PID namespace. NOT visible: the repo checkout and .env, base_dir (other projects, evidence, ledger,
jobstore), ~/.ssh, ~/.outer-loop*, approval dirs, systemd config, Plannotator, user MCP config/hooks/settings.
Network stays shared (the API needs it): loopback services remain reachable but every privileged one requires a
bearer token the Executor can no longer read. Residual risk is documented in docs/AUTONOMY_LIFECYCLE_V1.md.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Sequence

FLAG = "OUTER_LOOP_EXECUTOR_SANDBOX"
BWRAP = "/usr/bin/bwrap"
_ETC_RO = ("resolv.conf", "hosts", "nsswitch.conf", "ssl", "ca-certificates", "passwd", "group", "alternatives", "localtime", "ld.so.cache")


class SandboxError(RuntimeError):
    pass


def enabled() -> bool:
    return os.environ.get(FLAG) == "1"


def _git_dir(worktree: Path) -> Path:
    """The shared repo .git behind a linked worktree (`.git` file -> gitdir: <repo>/.git/worktrees/<n>)."""
    marker = worktree / ".git"
    if marker.is_dir():
        return marker
    m = re.match(r"gitdir:\s*(.+)", marker.read_text().strip()) if marker.is_file() else None
    if not m:
        raise SandboxError("worktree has no usable .git")
    return Path(m.group(1)).resolve().parents[1]  # <repo>/.git/worktrees/<n> -> <repo>/.git


def build(argv: Sequence[str], *, worktree: Path, home: Path, credentials: Path, ro_paths: Sequence[Path] = (),
          ro_files: Sequence[Path] = (), path_env: str = "/usr/bin:/bin", mounts_extra: Sequence[str] = (),
          claude_json: dict[str, Any] | None = None, bwrap: str = BWRAP,
          browser_cache: Path | None = None) -> list[str]:
    """Assemble the bwrap argv. Pure function of its inputs (unit-testable without bwrap)."""
    if not Path(bwrap).is_file():
        raise SandboxError("bubblewrap is required for the sandboxed Executor")
    worktree = Path(worktree).resolve(strict=True)
    git_dir = _git_dir(worktree).resolve(strict=True)
    cmd = [bwrap, "--die-with-parent", "--new-session", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup",
           "--tmpfs", "/", "--ro-bind", "/usr", "/usr"]
    for src in ("/bin", "/lib", "/lib64", "/sbin"):
        p = Path(src)
        if p.is_symlink():
            cmd += ["--symlink", str(p.resolve(strict=True)), src]
        elif p.exists():
            cmd += ["--ro-bind", src, src]
    cmd += ["--dir", "/etc"]
    for name in _ETC_RO:
        e = Path("/etc") / name
        if e.exists():
            cmd += ["--ro-bind", str(e.resolve()) if e.is_symlink() else str(e), str(e)]
    if Path("/run/systemd/resolve").is_dir():  # /etc/resolv.conf commonly points here
        cmd += ["--ro-bind", "/run/systemd/resolve", "/run/systemd/resolve"]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", str(home), "--dir", str(home / ".claude")]
    cmd += ["--bind", str(credentials), str(home / ".claude" / ".credentials.json")]  # the Executor's own API identity only
    if browser_cache is not None:
        cache = Path(browser_cache)
        if cache != home / ".cache" / "ms-playwright" or not cache.is_dir() or cache.is_symlink():
            raise SandboxError("browser cache must be the existing private Playwright cache")
        cmd += ["--dir", str(home / ".cache"), "--ro-bind", str(cache), str(cache)]
        # Playwright MCP writes its per-instance registry under cache/b.
        # Keep browser binaries read-only; give only the registry a private tmpfs.
        cmd += ["--tmpfs", str(cache / "b")]
    for p in ro_paths:
        cmd += ["--ro-bind", str(Path(p).resolve(strict=True)), str(p)]
    for f in ro_files:
        cmd += ["--ro-bind", str(Path(f).resolve(strict=True)), str(f)]
    cmd += ["--bind", str(worktree), str(worktree),
            "--bind", str(git_dir), str(git_dir),
            "--ro-bind", str(git_dir / "hooks"), str(git_dir / "hooks"),   # no hook injection into host git operations
            "--ro-bind", str(git_dir / "config"), str(git_dir / "config")]  # no core.hooksPath / alias / filter injection
    cmd += list(mounts_extra)
    env = {"PATH": path_env, "HOME": str(home), "LANG": "C.UTF-8", "TERM": "dumb",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "GIT_AUTHOR_NAME": "outer-loop-executor", "GIT_AUTHOR_EMAIL": "executor@outer-loop.invalid",
           "GIT_COMMITTER_NAME": "outer-loop-executor", "GIT_COMMITTER_EMAIL": "executor@outer-loop.invalid"}
    if browser_cache is not None:
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_cache)
    cmd += ["--clearenv"]
    for k, v in env.items():
        cmd += ["--setenv", k, v]
    cmd += ["--chdir", str(worktree), "--", *argv]
    return cmd


def from_env(argv: Sequence[str], worktree: Path) -> list[str]:
    """Production wiring: derive mounts from the worker's own configuration (no secrets read or copied)."""
    home = Path.home()
    creds = home / ".claude" / ".credentials.json"
    if not creds.is_file():
        raise SandboxError("Executor Claude credentials not found")
    launcher = Path(os.environ.get("OUTER_LOOP_CLAUDE_BIN", "claude"))
    node = shutil.which("node", path=os.environ.get("PATH", ""))
    ro: list[Path] = []
    path_dirs: list[str] = []
    if node:
        prefix = Path(node).resolve().parents[1]                      # <nvm>/versions/node/vX
        ro.append(prefix)
        path_dirs.append(str(Path(node).parent))
    for d in os.environ.get("PATH", "").split(":"):                    # keep only dirs that hold the launcher/native tools
        if d and "native-bin" in d and Path(d).is_dir():
            ro.append(Path(d)); path_dirs.append(d)
    ro_files = [launcher] if launcher.is_absolute() and launcher.is_file() else []
    it = iter(argv)
    for tok in it:                                                     # evidence-root files are not otherwise mounted
        if tok in ("--append-system-prompt-file", "--mcp-config"):
            ro_files.append(Path(next(it)))
    # normalise: never mount anything under .ssh/.outer-loop*/approval/systemd by accident
    bad = re.compile(r"(\.ssh|\.outer-loop|outer-loop-approval|systemd|\.env$)")
    for p in [*ro, *ro_files]:
        if bad.search(str(p)):
            raise SandboxError(f"refusing to mount sensitive path {p}")
    browser_cache = None
    if os.environ.get("OUTER_LOOP_EXECUTOR_BROWSER", "0") == "1":
        if os.environ.get(FLAG) != "1" or os.environ.get("OUTER_LOOP_SANDBOX_DISABLED") == "1":
            raise SandboxError("browser MCP requires enabled executor Bubblewrap sandbox")
        browser_cache = home / ".cache" / "ms-playwright"
        if not browser_cache.is_dir():
            raise SandboxError("Playwright Chromium cache missing; install browsers on the host first")
        playwright = shutil.which("playwright-mcp", path=os.environ.get("PATH", ""))
        if not playwright or not node:
            raise SandboxError("playwright-mcp and node must be installed in the Executor Node toolchain")
        node_prefix = Path(node).resolve().parents[1]
        if not Path(playwright).resolve().is_relative_to(node_prefix):
            raise SandboxError("playwright-mcp must be installed within the mounted Node toolchain")
        if "--mcp-config" not in argv or "--strict-mcp-config" not in argv:
            raise SandboxError("browser MCP requires a dedicated strict MCP configuration")
    # Additional capability bundles are administrator-provisioned, opt-in,
    # and mounted read-only. Existing permission and browser behavior is unchanged.
    from .executor_capabilities import toolchain_mounts
    extra_mounts, extra_bins = toolchain_mounts(
        os.environ.get("OUTER_LOOP_EXECUTOR_TOOLCHAIN_PROFILES", ""))
    return build(argv, worktree=worktree, home=home, credentials=creds, ro_paths=ro, ro_files=ro_files,
                 path_env=":".join([*extra_bins, *path_dirs, "/usr/bin", "/bin"]),
                 browser_cache=browser_cache, mounts_extra=extra_mounts)
