"""Additive Executor capability inventory and sandbox visibility certification.

No tools are installed, no mounts are added, and no MCP server is granted here.
A capability is not certified functional merely because its executable is found.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

# Binaries are indicative only. The certify command probes the *real* bwrap
# launcher and separates visibility from functional/device tests.
PROFILES: dict[str, dict[str, tuple[str, ...]]] = {
    "core": {
        "required": ("python3", "node", "git", "bash", "make"),
        "optional": ("npm", "npx", "uv", "pip", "pytest"),
    },
    "web": {
        "required": ("node", "npm", "playwright-mcp"),
        "optional": ("pnpm", "yarn", "npx", "curl", "axe", "lighthouse"),
    },
    "desktop": {
        "required": ("Xvfb", "xdpyinfo"),
        "optional": ("xauth", "xwd", "import", "wmctrl", "xdotool"),
    },
    "data": {
        "required": ("python3", "sqlite3"),
        "optional": ("psql", "pg_isready", "redis-cli", "mongosh", "dbt"),
    },
    "native": {
        "required": ("gcc", "g++", "cmake"),
        "optional": ("clang", "gdb", "cargo", "rustc", "go", "java", "javac", "dotnet", "gradle"),
    },
    "creative": {
        "required": ("blender",),
        "optional": ("godot", "unity", "ffmpeg", "convert", "magick", "gimp"),
    },
    "ai_data": {
        "required": ("python3",),
        "optional": ("jupyter", "jupyter-lab", "nvidia-smi", "vainfo"),
    },
    "quality": {
        "required": ("python3", "git"),
        "optional": ("ruff", "mypy", "bandit", "semgrep", "trivy", "gitleaks", "hyperfine", "hey", "k6"),
    },
    "artifacts": {
        "required": ("python3",),
        "optional": ("pandoc", "pdftotext", "pdfinfo", "libreoffice", "ffmpeg", "magick"),
    },
    "containers": {
        "required": ("docker",),
        "optional": ("podman", "buildah"),
    },
}

# A visible binary is NOT proof of usability. Especially these facilities:
# Docker host sockets, X11 sockets, DB connections and GPU devices are never
# mounted/provided automatically.
PROHIBITED_AUTOMATIC_EXPOSURE = (
    "/var/run/docker.sock", "/run/podman/podman.sock", "/tmp/.X11-unix",
    "/dev/dri", "/dev/nvidia0", "/home/aipc/.ssh", "/home/aipc/.claude.json",
)


def selected_profiles(names: str | list[str]) -> tuple[str, ...]:
    if isinstance(names, str):
        items = names.split(",") if names else list(PROFILES)
    else:
        items = names
    result = tuple(dict.fromkeys(x.strip() for x in items if x.strip()))
    unknown = [x for x in result if x not in PROFILES]
    if unknown:
        raise ValueError("unknown capability profiles: " + ", ".join(unknown))
    if not result:
        raise ValueError("at least one profile is required")
    return result



# Optional administrator-provisioned read-only toolchain bundles.
# This is a fixed, narrow root, not a configurable arbitrary host bind.
TOOLCHAIN_ROOT = Path("/opt/aipc/executor-toolchains")


def toolchain_mounts(profile_names: str, *, root: Path = TOOLCHAIN_ROOT) -> tuple[list[str], list[str]]:
    """Explicit read-only toolchain mounts; never include host sockets or HOME.

    Empty configuration preserves the existing Executor launch exactly.
    Toolchain paths are installed by the AI-device operator, not by tasks.
    """
    if not profile_names.strip():
        return [], []
    names = selected_profiles(profile_names)
    if root != TOOLCHAIN_ROOT or root.is_symlink() or not root.is_dir():
        raise ValueError("trusted Executor toolchain root not present")
    mounts: list[str] = []
    paths: list[str] = []
    for name in names:
        folder = root / name
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("toolchain profile not installed: " + name)
        if folder.resolve(strict=True) != folder:
            raise ValueError("toolchain profile resolves outside trusted root: " + name)
        mounts.extend(["--ro-bind", str(folder), str(folder)])
        bin_dir = folder / "bin"
        if bin_dir.is_dir() and not bin_dir.is_symlink():
            paths.append(str(bin_dir))
    return mounts, paths


def probe_script(names: tuple[str, ...]) -> str:
    """Small, dependency-free probe executable inside the actual bwrap."""
    binaries = sorted({b for n in names for group in PROFILES[n].values() for b in group})
    return (
        "import json,shutil,os;"
        "b=" + repr(binaries) + ";"
        "print(json.dumps({'tools':{x:shutil.which(x) for x in b},"
        "'home':os.environ.get('HOME'),'path':os.environ.get('PATH'),"
        "'display':os.environ.get('DISPLAY'),"
        "'sensitive_visible':{x:os.path.exists(x) for x in "
        + repr(list(PROHIBITED_AUTOMATIC_EXPOSURE)) + "}},sort_keys=True))"
    )


def summarize(raw: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    tools = raw["tools"]
    out: dict[str, Any] = {}
    for name in names:
        spec = PROFILES[name]
        required = {t: tools.get(t) for t in spec["required"]}
        optional = {t: tools.get(t) for t in spec["optional"]}
        out[name] = {
            "presence": "PRESENT" if all(required.values()) else "MISSING_TOOLS",
            "required": required,
            "optional": optional,
            "functional_test": "NOT_RUN",
        }
    return out


def inventory(names: tuple[str, ...]) -> dict[str, Any]:
    tools = sorted({b for n in names for group in PROFILES[n].values() for b in group})
    raw = {
        "tools": {b: shutil.which(b) for b in tools},
        "home": str(Path.home()), "path": os.environ.get("PATH"),
        "display": os.environ.get("DISPLAY"),
        "sensitive_visible": {},  # Host-side presence intentionally not reported.
    }
    return {"scope": "host", "profiles": summarize(raw, names), "note": "Presence only; not sandbox or functional certification"}


def certify_sandbox(names: tuple[str, ...], worktree: Path) -> dict[str, Any]:
    """Run presence/isolation probe using the production sandbox assembly.

    Requires the normal Executor credentials and enabled sandbox. Does NOT
    invoke Claude or perform any privileged service action.
    """
    from . import executor_sandbox_v1 as sandbox

    if not sandbox.enabled() or os.environ.get("OUTER_LOOP_SANDBOX_DISABLED") == "1":
        raise RuntimeError("real Executor Bubblewrap must be enabled")
    worktree = worktree.resolve(strict=True)
    if not worktree.is_dir():
        raise ValueError("worktree must be a directory")
    script = probe_script(names)
    argv = ["/usr/bin/python3", "-c", script]
    # The production sandbox's browser opt-in checks require a dedicated
    # strict MCP config file. Pass a temporary empty, non-privileged config.
    with tempfile.TemporaryDirectory(prefix="outer-loop-capability-") as tmp:
        if os.environ.get("OUTER_LOOP_EXECUTOR_BROWSER") == "1":
            mcp = Path(tmp) / "browser-mcp.json"
            mcp.write_text('{"mcpServers":{}}', encoding="utf-8")
            argv += ["--mcp-config", str(mcp), "--strict-mcp-config"]
        command = sandbox.from_env(argv, worktree)
        result = subprocess.run(command, capture_output=True, text=True, timeout=30,
                                check=False)
    if result.returncode:
        raise RuntimeError("sandbox probe failed (rc=%s): %s" % (
            result.returncode, result.stderr[-700:]))
    raw = json.loads(result.stdout)
    exposed = [p for p, v in raw.get("sensitive_visible", {}).items() if v]
    # The actual worktree may itself sit below one of the designated host
    # paths, but the listed resources must never be provided as host mounts.
    if exposed:
        raise RuntimeError("sandbox isolation FAILED; sensitive paths visible: " + ", ".join(exposed))
    return {
        "scope": "executor_bubblewrap", "profiles": summarize(raw, names),
        "isolation": "PASS", "functional_tests": "NOT_RUN",
        "note": "Binary visibility + path isolation only; not working GUI, database, Docker or GPU",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", default="", help="Comma-separated profile names (default: all)")
    parser.add_argument("--sandbox-worktree", type=Path,
                        help="Probe with production Executor Bubblewrap on this existing worktree")
    parser.add_argument("--require-present", action="store_true",
                        help="Fail if any requested required binary is missing")
    parser.add_argument("--output", type=Path, help="Write JSON result atomically")
    args = parser.parse_args(argv)
    names = selected_profiles(args.profiles)
    report = certify_sandbox(names, args.sandbox_worktree) if args.sandbox_worktree else inventory(names)
    report["selected"] = list(names)
    data = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".capability-", dir=str(args.output.parent))
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(data)
            os.replace(name, args.output)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    print(data, end="")
    if args.require_present and any(x["presence"] != "PRESENT" for x in report["profiles"].values()):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
