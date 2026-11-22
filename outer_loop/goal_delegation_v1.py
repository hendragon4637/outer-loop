"""Validated, bounded Principal -> Claude Code /goal delegation contract (v1).

Contracts are *declared* by the Principal. This module verifies structure,
binding hashes/IDs and safe goal construction; it does NOT authenticate the
human owner or prove Plannotator messages. Existing factory approval, strict
MCP role and run-state gates remain authoritative. No Claude invocation here.

The CLI supports /goal in print mode starting in Claude Code 2.1.139.
The separate goal evaluator reads the conversation, not local files; its
verdict must never become an independent factory review receipt.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from typing import Any

SCHEMA = "executor-goal-contract.v1"
SHA = re.compile(r"^[0-9a-f]{64}$")
REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/#@+-]{2,191}$")
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
MIN_VERSION = (2, 1, 139)
MAX_GOAL_CONDITION = 4000


def _bounded_text(value: Any, name: str, max_size: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= max_size:
        raise ValueError(f"{name} must be a nonempty bounded string")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f"{name} must not contain control characters")
    return value.strip()


def validate_goal_contract(contract: dict[str, Any], *, thread_id: str,
                           run_id: str, max_turns: int,
                           timeout_s: int) -> dict[str, Any]:
    """Produce canonical, deterministic, fully bounded contract data."""
    if not isinstance(contract, dict):
        raise ValueError("Principal goal contract must be an object")
    expected = {
        "schema_version", "north_star_ref", "north_star_sha256",
        "task_spec_ref", "task_spec_sha256", "manifest_version",
        "manifest_sha256", "approval_ref", "thread_id", "run_id",
        "acceptance_criteria", "evidence_requirements",
    }
    if set(contract) != expected:
        raise ValueError("Principal goal contract has missing or unknown fields")
    if contract["schema_version"] != SCHEMA:
        raise ValueError("unsupported goal contract schema")
    values = {"schema_version": SCHEMA}
    for key in ("north_star_ref", "task_spec_ref", "manifest_version",
                "approval_ref", "thread_id", "run_id"):
        value = _bounded_text(contract[key], key, 192)
        if not REF.fullmatch(value):
            raise ValueError(f"{key} is not a valid reference identifier")
        values[key] = value
    for key in ("north_star_sha256", "task_spec_sha256", "manifest_sha256"):
        value = _bounded_text(contract[key], key, 64)
        if not SHA.fullmatch(value):
            raise ValueError(f"{key} must be a lowercase 64-character SHA-256")
        values[key] = value
    if values["thread_id"] != thread_id or values["run_id"] != run_id:
        raise ValueError("goal contract run/thread binding mismatch")
    for key, bound in (("acceptance_criteria", 12), ("evidence_requirements", 10)):
        items = contract[key]
        if not isinstance(items, list) or not 1 <= len(items) <= bound:
            raise ValueError(f"{key} must have 1..{bound} entries")
        values[key] = [_bounded_text(item, key, 180) for item in items]
        if len(set(values[key])) != len(values[key]):
            raise ValueError(f"{key} contains duplicate entries")
    if not 1 <= max_turns <= 100 or not 60 <= timeout_s <= 21600:
        raise ValueError("invalid delegated execution budget")
    # All delegated work is scoped to the Principal's exact approved run,
    # but the references alone are not authenticated authorization receipts.
    return values


def contract_sha256(contract: dict[str, Any]) -> str:
    raw = json.dumps(contract, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def build_goal_condition(contract: dict[str, Any], *, max_turns: int,
                         timeout_s: int) -> str:
    """Build one slash-command condition (< 4,000 chars) for claude -p.

    All detail outside this condition stays in --append-system-prompt. The
    condition itself is a directive; no extra non-command turn is needed.
    """
    lines = [
        f"Implement delegated run {contract['run_id']} under the Principal's approved task.",
        f"North Star {contract['north_star_ref']} (SHA256 {contract['north_star_sha256']}).",
        f"Task spec {contract['task_spec_ref']} (SHA256 {contract['task_spec_sha256']}).",
        f"Approved manifest {contract['manifest_version']} (SHA256 {contract['manifest_sha256']}).",
        f"Owner approval reference {contract['approval_ref']}; evidence thread {contract['thread_id']}.",
        "Goal reached only when ALL criteria have genuine test/artifact evidence:",
    ]
    lines.extend(f"{n}. {item}" for n, item in enumerate(contract["acceptance_criteria"], 1))
    lines.append("Provide proof for:")
    lines.extend(f"{n}. {item}" for n, item in enumerate(contract["evidence_requirements"], 1))
    lines.extend([
        "Read the full task and bound playbooks from your appended instructions.",
        "Report the test command, its summary lines, evidence paths, and worktree HEAD (Outer Loop captures exit codes itself).",
        "Do not merge, deploy, approve references, or claim independent external review.",
        "Report BLOCKED only if a permission, sandbox or quota boundary stops you from editing, committing or running plain make test; a denied optional diagnostic, pipeline or MCP read is not a blocker.",
        f"Stop after at most {max_turns} turns or {timeout_s} seconds; if unmet, report INCOMPLETE.",
    ])
    condition = "\n".join(lines)
    if len(condition) > MAX_GOAL_CONDITION:
        raise ValueError("Principal goal condition exceeds native /goal 4000-character limit")
    return condition


def build_goal_prompt(contract: dict[str, Any], legacy_task_prompt: str) -> str:
    """Append to the *default* Claude system prompt; don't override safety."""
    return (
        legacy_task_prompt
        + "\n## Principal goal delegation (declared, not independently authenticated)\n"
        + json.dumps(contract, sort_keys=True, indent=2, ensure_ascii=False)
        + "\nRequired behavior: Execute all bounded task acceptance criteria, "
          "record real evidence; retain the existing factory approval boundaries. "
          "Do not treat /goal evaluator success as independent acceptance. "
          "If a separate stop condition or permission boundary blocks completion, "
          "report that truthfully rather than fabricate a PASS.\n"
    )


def claude_goal_version(binary: str) -> str:
    """Read only the CLI version, never launch an LLM or consume API credits."""
    proc = subprocess.run([binary, "--version"], capture_output=True,
                          text=True, timeout=8, check=False)
    if proc.returncode:
        raise RuntimeError("Claude CLI version preflight failed")
    found = VERSION.search(proc.stdout)
    if not found:
        raise RuntimeError("Claude CLI version could not be parsed")
    version = tuple(map(int, found.groups()))
    if version < MIN_VERSION:
        raise RuntimeError("Claude Code /goal requires >= 2.1.139")
    return ".".join(map(str, version))
