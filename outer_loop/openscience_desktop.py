"""Narrow, safe adapter for the upstream Open Science Desktop `osd` CLI.

This adapter does not install/manage Open Science Desktop and never handles secrets.
It invokes only documented project/session/file operations using argv (no shell).
"""
from __future__ import annotations
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


class OpenScienceDesktopError(RuntimeError):
    pass


@dataclass(frozen=True)
class CommandResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


class OpenScienceDesktopClient:
    def __init__(self, executable: str | None = None, timeout: int = 1800):
        self.executable = executable or shutil.which("osd")
        self.timeout = timeout
        if not self.executable:
            raise OpenScienceDesktopError("Open Science Desktop CLI 'osd' not found; install it from ai4s-research/open-science Releases.")

    def _run(self, args: Sequence[str], *, timeout: int | None = None) -> CommandResult:
        if not args or any(not isinstance(a, str) or "\x00" in a for a in args):
            raise ValueError("CLI arguments must be non-empty strings without NUL bytes")
        argv = (self.executable, *args)
        try:
            p = subprocess.run(argv, text=True, capture_output=True, timeout=timeout or self.timeout, check=False, shell=False)
        except subprocess.TimeoutExpired as exc:
            raise OpenScienceDesktopError(f"osd command timed out after {exc.timeout}s; inspect the workbench before retrying") from exc
        result = CommandResult(argv, p.returncode, p.stdout, p.stderr)
        if p.returncode:
            raise OpenScienceDesktopError(f"osd command failed ({p.returncode}): {p.stderr.strip() or p.stdout.strip()}")
        return result

    def version(self) -> CommandResult:
        return self._run(["--version"], timeout=15)

    def create_project(self, name: str) -> CommandResult:
        if not name.strip():
            raise ValueError("Project name is required")
        return self._run(["project", "new", name])

    def create_session(self, project: str) -> CommandResult:
        if not project.strip():
            raise ValueError("Project name is required")
        return self._run(["session", "new", "--project", project])

    def send_and_wait(self, session_id: str, prompt: str, *, model: str | None = None) -> CommandResult:
        if not session_id.strip() or not prompt.strip():
            raise ValueError("Session ID and prompt are required")
        from .runtime_guardrails import mode, RuntimeGuardViolation
        if mode() == "strict":
            raise RuntimeGuardViolation("Open Science Desktop LLM sessions on Ubuntu are disabled in strict mode")
        args = ["session", "send", session_id, prompt, "--wait", "--json"]
        if model:
            if any(c.isspace() for c in model) or "/" not in model:
                raise ValueError("Model must use provider/model notation")
            args.extend(["--model", model])
        return self._run(args)

    def list_files(self, path: str = ".") -> CommandResult:
        return self._run(["fs", "ls", path])

    def export_file(self, path: str, output: Path) -> CommandResult:
        output = output.expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        return self._run(["fs", "get", path, "--output", str(output)])
