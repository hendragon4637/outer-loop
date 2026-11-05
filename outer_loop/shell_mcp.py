"""Shell on the AI device for the principal agent, over SSH stdio (launcher: mcp-shell-ssh.sh).

Unlike remote_admin_mcp.py this is deliberately general: the owner chose full control of the
device from Claude Desktop. Guards that remain:
  * every call is appended to <base>/.rails/shell_actions.jsonl (command text, exit code, root or not);
  * as_root=True needs human_confirmed=true + approved_by=<a person's name> (human_controls) and
    passwordless sudo for the SSH user; it fails closed if sudo asks for a password;
  * off switch: OUTER_LOOP_SHELL_MCP=0 in .env, or remove the Desktop entry.
Do not put secrets in a command line: the first 500 characters are logged.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP

from . import flags, human_controls

MAX_OUT = 20_000
mcp = FastMCP("outer-loop-ai-device-shell", instructions=(
    "Run shell commands on the AI device as the SSH user, or as root with as_root=true after a person "
    "confirmed it in this conversation. Every call is logged."))


def _base() -> Path:
    raw = os.environ.get("OUTER_LOOP_MCP_BASE_DIR")
    if not raw:
        raise ValueError("OUTER_LOOP_MCP_BASE_DIR is not set; start this server through mcp-shell-ssh.sh")
    return Path(raw).resolve()


def _log(base: Path, row: dict) -> None:
    d = base / ".rails"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "shell_actions.jsonl").open("a") as fh:
        fh.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), **row}) + "\n")


def run(command: str, timeout: int = 120, as_root: bool = False, cwd: Optional[str] = None,
        human_confirmed: bool = False, approved_by: str = "") -> dict:
    if not flags.enabled("OUTER_LOOP_SHELL_MCP"):
        raise ValueError("SHELL_MCP_OFF: the AI-device shell is switched off (OUTER_LOOP_SHELL_MCP=0)")
    from .runtime_guardrails import mode, RuntimeGuardViolation
    if mode() == "strict":
        raise RuntimeGuardViolation("strict mode disables unrestricted AI-device shell MCP; use scoped deterministic tools")
    base = _base()
    if as_root:
        human_controls.require(base, "shell_run_root", human_confirmed=human_confirmed, approved_by=approved_by, detail=command)
    argv = ["sudo", "-n", "bash", "-lc", command] if as_root else ["bash", "-lc", command]
    timeout = max(1, min(timeout, 1800))
    try:
        p = subprocess.run(argv, cwd=cwd or None, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        rc, out = p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired as exc:
        partial = exc.stdout or ""
        if isinstance(partial, bytes):
            partial = partial.decode(errors="replace")
        rc, out = 124, f"timed out after {timeout}s\n{partial}"
    _log(base, {"command": command[:500], "as_root": as_root, "cwd": cwd, "returncode": rc})
    return {"returncode": rc, "output": out[-MAX_OUT:], "truncated": len(out) > MAX_OUT}


@mcp.tool()
def shell_run(command: str, timeout: int = 120, as_root: bool = False, cwd: Optional[str] = None,
              human_confirmed: bool = False, approved_by: str = "") -> dict:
    """Run `bash -lc <command>` on the AI device. timeout 1-1800 s. as_root=true runs it under `sudo -n` and needs
    human_confirmed=true plus approved_by=<the person's own name>, only after they said yes in this conversation."""
    return run(command, timeout, as_root, cwd, human_confirmed, approved_by)


if __name__ == "__main__":
    mcp.run(transport="stdio")
