"""Controlled factory dogfooding: isolated Git worktrees, bounded checks, review bundles.

This module never merges, pushes, deploys, or grants production credentials.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

PROTECTED_PREFIXES = (
    ".github/workflows/", "outer_loop/intelligence/schemas/",
    "outer_loop/rails.py", "outer_loop/remote_admin_mcp.py",
    "outer_loop/policy.py", "outer_loop/evaluation_policy.py",
    "outer_loop/intelligence/", "outer_loop/judge_metrics.py",
    "outer_loop/judge_prompts.py", "outer_loop/evaluation_runner.py",
    "outer_loop/golden_labels.py", "outer_loop/rails.py",
    "outer_loop/data_routing.py", "outer_loop/write_tiers.py",
)
PROTECTED_NAMES = {"pyproject.toml", "requirements.txt", "outer_loop/requirements.txt"}
ALLOWED_CHECKS = {
    "pytest": "pytest",
    "compileall": "compileall",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run(argv: Sequence[str], *, cwd: Path, timeout: int = 300,
         tool_dir: Path | None = None) -> subprocess.CompletedProcess:
    path = "/usr/local/bin:/usr/bin:/bin"
    if tool_dir is not None:
        path = f"{tool_dir}:{path}"
    return subprocess.run(list(argv), cwd=str(cwd), shell=False, capture_output=True,
                          text=True, timeout=timeout,
                          env={"PATH": path, "HOME": str(cwd),
                               "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})


def _check_argv(check: str) -> tuple[str, ...]:
    """Build an allowlisted check command with this process's verified interpreter."""
    module = ALLOWED_CHECKS[check]
    raw = Path(sys.executable)
    if not raw.is_absolute():
        raise RuntimeError("self-improvement check interpreter must be an absolute path")
    try:
        interpreter = raw.resolve(strict=True)
    except OSError as exc:
        raise RuntimeError("self-improvement check interpreter is unavailable") from exc
    if (not raw.is_file() or not os.access(raw, os.X_OK) or
            not interpreter.is_file() or not os.access(interpreter, os.X_OK) or
            not raw.name.startswith("python") or not interpreter.name.startswith("python")):
        raise RuntimeError("self-improvement check interpreter is not an executable Python binary")
    # Execute through the original absolute path so a virtual environment's
    # adjacent pyvenv.cfg remains effective; resolution above only validates
    # the target and prevents a dangling or non-Python interpreter link.
    return (str(raw), "-m", module)


def _approved_node_tool_dir() -> Path:
    """Select one approved Node installation, never an arbitrary PATH directory.

    An administrator may pin an explicit installation directory via
    OUTER_LOOP_SI_NODE_BIN_DIR. Without that setting only the current user's
    versioned NVM installation is accepted; a PATH-shadow executable elsewhere
    fails closed. This is an execution-path trust policy, not a binary digest pin.
    """
    configured = os.environ.get("OUTER_LOOP_SI_NODE_BIN_DIR")
    if configured:
        candidate = Path(configured)
        if not candidate.is_absolute() or candidate.is_symlink():
            raise RuntimeError("self-improvement Node tool directory must be an absolute real directory")
    else:
        discovered = shutil.which("node")
        if not discovered:
            raise RuntimeError("self-improvement Node tool directory is unavailable")
        candidate = Path(discovered).parent
        home = Path.home().resolve()
        nvm_root = home / ".nvm" / "versions" / "node"
        if (candidate.name != "bin" or candidate.parent.parent != nvm_root or
                not re.fullmatch(r"v\\d+\\.\\d+\\.\\d+", candidate.parent.name)):
            raise RuntimeError("self-improvement Node tools must use an approved versioned NVM bin directory")
    if not candidate.is_dir() or candidate.is_symlink():
        raise RuntimeError("self-improvement Node tool directory is unavailable")
    meta = candidate.stat()
    if meta.st_uid not in (0, os.geteuid()) or meta.st_mode & 0o022:
        raise RuntimeError("self-improvement Node tool directory ownership/mode is unsafe")
    return candidate


def _verified_tool(name: str, tool_dir: Path) -> Path:
    """Use a fixed named executable in the approved directory, never PATH search."""
    if name not in {"node", "repomix"}:
        raise RuntimeError("self-improvement check dependency is not allowlisted")
    raw = tool_dir / name
    try:
        resolved = raw.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(f"self-improvement check dependency is unavailable: {name}") from exc
    # Repomix is commonly an NVM npm symlink into ../lib/node_modules.
    # Keep the target within the same versioned node installation.
    install_root = tool_dir.parent.resolve()
    if (not raw.is_file() or not resolved.is_file() or
            not os.access(raw, os.X_OK) or
            resolved != install_root and install_root not in resolved.parents or
            resolved.stat().st_uid not in (0, os.geteuid()) or
            resolved.stat().st_mode & 0o022):
        raise RuntimeError(f"self-improvement check dependency is unsafe: {name}")
    return raw


def _check_tool_dir() -> tempfile.TemporaryDirectory[str]:
    """Expose only repomix and node to frozen tests, never the full NVM bin dir."""
    approved = _approved_node_tool_dir()
    tools = {name: _verified_tool(name, approved) for name in ("repomix", "node")}
    temporary = tempfile.TemporaryDirectory(prefix="factory-si-check-")
    root = Path(temporary.name)
    root.chmod(0o700)
    for name, source in tools.items():
        (root / name).symlink_to(source)
    return temporary


def _git(repo: Path, *args: str, timeout: int = 120) -> str:
    p = _run(("git", *args), cwd=repo, timeout=timeout)
    if p.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout.strip()


def _safe_id(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", value):
        raise ValueError("mission id must use 1-64 letters, numbers, dots, underscores, or hyphens")
    return value


class SelfImprovementManager:
    def __init__(self, base_dir: str | Path):
        self.base = Path(base_dir).expanduser().resolve()
        self.root = self.base / "self_improvement"
        self.worktrees = self.root / "worktrees"
        self.missions = self.root / "missions"
        self.worktrees.mkdir(parents=True, exist_ok=True)
        self.missions.mkdir(parents=True, exist_ok=True)

    def _mission_file(self, mission_id: str) -> Path:
        return self.missions / f"{_safe_id(mission_id)}.json"

    def _load(self, mission_id: str) -> dict[str, Any]:
        p = self._mission_file(mission_id)
        if not p.is_file():
            raise FileNotFoundError(f"unknown self-improvement mission: {mission_id}")
        return json.loads(p.read_text(encoding="utf-8"))

    def _save(self, mission: dict[str, Any]) -> None:
        p = self._mission_file(mission["mission_id"])
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(mission, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(p)

    def create(self, repo: str | Path, title: str, objective: str, *, base_ref: str = "HEAD") -> dict[str, Any]:
        source = Path(repo).expanduser().resolve()
        if not source.is_dir() or not (source / ".git").exists():
            raise ValueError("repo must be an existing Git working tree")
        if not title.strip() or not objective.strip():
            raise ValueError("title and objective are required")
        if len(title) > 200 or len(objective) > 10000:
            raise ValueError("title/objective exceeds size limits")
        if _git(source, "status", "--porcelain"):
            raise ValueError("source repository must have a clean working tree to establish a reproducible baseline")
        baseline = _git(source, "rev-parse", base_ref)
        mission_id = str(uuid.uuid4())
        branch = f"factory-si/{mission_id[:8]}"
        worktree = (self.worktrees / mission_id).resolve()
        if self.worktrees not in worktree.parents:
            raise ValueError("worktree path escaped configured root")
        p = _run(("git", "worktree", "add", "-b", branch, str(worktree), baseline), cwd=source)
        if p.returncode:
            raise RuntimeError(f"could not create isolated worktree: {p.stderr.strip()}")
        mission = {
            "mission_id": mission_id, "title": title.strip(), "objective": objective.strip(),
            "source_repo": str(source), "worktree": str(worktree), "branch": branch,
            "baseline_commit": baseline, "created_at": _now(), "updated_at": _now(),
            "status": "candidate_in_progress", "checks": [], "proposal": None,
            "authority": {"may_commit": True, "may_push": False, "may_merge": False,
                          "may_deploy": False, "may_modify_protected_controls": False},
            "policy": "human approval required for merge or deployment",
        }
        self._save(mission)
        return mission

    def inspect(self, mission_id: str) -> dict[str, Any]:
        m = self._load(mission_id)
        wt = Path(m["worktree"])
        if not wt.is_dir():
            raise RuntimeError("mission worktree is missing")
        m["head_commit"] = _git(wt, "rev-parse", "HEAD")
        m["working_tree_clean"] = not bool(_git(wt, "status", "--porcelain"))
        m["changed_files"] = _git(wt, "diff", "--name-only", m["baseline_commit"]).splitlines()
        return m

    def run_check(self, mission_id: str, check: str, *, timeout: int = 300) -> dict[str, Any]:
        if check not in ALLOWED_CHECKS:
            raise ValueError(f"unsupported check {check!r}; allowed: {', '.join(ALLOWED_CHECKS)}")
        if timeout < 1 or timeout > 1800:
            raise ValueError("timeout must be 1..1800 seconds")
        m = self._load(mission_id)
        wt = Path(m["worktree"]).resolve()
        if not wt.is_dir() or self.worktrees not in wt.parents:
            raise RuntimeError("mission worktree is missing or outside isolation root")
        check_argv = _check_argv(check)
        argv = (*check_argv, ".") if check == "compileall" else (*check_argv, "-q")
        try:
            if check == "pytest":
                with _check_tool_dir() as tool_dir:
                    p = _run(argv, cwd=wt, timeout=timeout, tool_dir=Path(tool_dir))
            else:
                p = _run(argv, cwd=wt, timeout=timeout)
            result = {"check": check, "argv": list(argv), "returncode": p.returncode,
                      "passed": p.returncode == 0, "stdout": p.stdout[-12000:],
                      "stderr": p.stderr[-12000:], "completed_at": _now()}
        except subprocess.TimeoutExpired as exc:
            result = {"check": check, "argv": list(argv), "returncode": None,
                      "passed": False, "stdout": str(exc.stdout or "")[-12000:],
                      "stderr": "check timed out", "completed_at": _now()}
        m["checks"].append(result)
        m["updated_at"] = _now()
        self._save(m)
        return result

    def proposal(self, mission_id: str) -> dict[str, Any]:
        m = self._load(mission_id)
        wt = Path(m["worktree"]).resolve()
        if not wt.is_dir() or self.worktrees not in wt.parents:
            raise RuntimeError("mission worktree is missing or outside isolation root")
        changed = _git(wt, "diff", "--name-only", m["baseline_commit"]).splitlines()
        untracked = _git(wt, "ls-files", "--others", "--exclude-standard").splitlines()
        changed = sorted(set(changed + untracked))
        protected = [p for p in changed if p in PROTECTED_NAMES or any(p.startswith(x) for x in PROTECTED_PREFIXES)]
        diff_parts = [_git(wt, "diff", "--no-ext-diff", "--no-color", m["baseline_commit"], "--", ".")]
        # Include untracked text files in the review artifact; `git diff` omits them.
        import difflib
        for rel in untracked:
            candidate = (wt / rel).resolve()
            if wt not in candidate.parents or not candidate.is_file():
                continue
            try:
                content = candidate.read_text(encoding="utf-8").splitlines(keepends=True)
            except (UnicodeDecodeError, OSError):
                diff_parts.append(f"\nBinary or unreadable untracked file omitted: {rel}\n")
                continue
            diff_parts.extend(difflib.unified_diff([], content, fromfile="/dev/null", tofile=f"b/{rel}"))
        diff = "".join(diff_parts)
        digest = hashlib.sha256(diff.encode()).hexdigest()
        checks = m.get("checks", [])
        checks_passed = bool(checks) and all(c["passed"] for c in checks)
        review_status = ("blocked_protected_changes" if protected else
                         "requires_independent_review" if checks_passed else "blocked_checks")
        summary = {"mission_id": mission_id, "title": m["title"], "objective": m["objective"],
                   "baseline_commit": m["baseline_commit"], "candidate_commit": _git(wt, "rev-parse", "HEAD"),
                   "changed_files": changed, "protected_file_changes": protected,
                   "diff_sha256": digest, "diff": diff[:50000],
                   "checks": checks, "all_recorded_checks_passed": checks_passed,
                   "review_status": review_status,
                   "release_authority": "human_only", "created_at": _now()}
        m["proposal"] = {k: v for k, v in summary.items() if k != "diff"}
        m["status"] = "awaiting_independent_review" if review_status == "requires_independent_review" else "proposal_blocked"
        m["updated_at"] = _now()
        self._save(m)
        out = self.root / "proposals" / f"{mission_id}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        return {k: v for k, v in summary.items() if k != "diff"} | {"proposal_file": str(out)}

    def list_missions(self, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1 or limit > 1000:
            raise ValueError("limit must be 1..1000")
        rows = [json.loads(p.read_text(encoding="utf-8")) for p in self.missions.glob("*.json")]
        rows.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return [{k: v for k, v in x.items() if k not in {"objective", "checks"}} for x in rows[:limit]]
