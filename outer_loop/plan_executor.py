"""
Resolves a single acceptance criterion via its compiled evaluation-plan
entry, when possible, without spawning a full sandboxed coding-agent
harness through promptfoo. Part of the opt-in compile_evaluation_plan /
await_evaluation_plan stage -- see graph.py, nodes.py, and
outer_loop_golden_set_design.md for the fuller design.

`resolve_via_plan` returns an EvaluationFinding-shaped dict, or None to
signal "this criterion still needs a full agentic pass." evaluate()
(nodes.py) is the only caller, and it owns falling back to promptfoo for
anything this returns None for -- including method="use-live-artifact",
any method this module doesn't recognize, and any narrow check that
itself couldn't produce a trustworthy answer.

Two genuinely different mechanisms live here, matching the plan's four
methods:
  - run-script: fully deterministic, no LLM call at all. Runs the plan
    entry's `script`; exit code 0 is a pass, nonzero is a fail, combined
    stdout/stderr is the reason. Nothing here second-guesses a script's
    exit code -- that's the point of this method existing.
  - read-code / read-output-file: not deterministic (judging a
    criterion against a file's actual content is still a language-
    understanding task) but narrowly scoped -- one plain, non-agentic
    LLM call over just the file at `location`, no tools, no access to
    the rest of the worktree. Cheaper than a spawned harness, not free.

use-live-artifact, and any method this module doesn't know how to
resolve, always return None -- there's no attempt here to approximate a
live-artifact check with a file read.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Optional

from langchain_core.runnables import RunnableConfig

from . import git_ops
from .llm import call_json, get_llm
from .prompts import PLAN_FILE_CHECK

_NARROW_FILE_METHODS = ("read-code", "read-output-file")


def _llm_kwargs(config: RunnableConfig) -> dict[str, Any]:
    # Deliberately duplicated from nodes.py's own private helper rather
    # than imported -- small enough to keep this module decoupled from
    # nodes.py's internals rather than reaching across for a one-liner.
    configurable = config.get("configurable") or {}
    kwargs: dict[str, Any] = {"callbacks": configurable.get("langfuse_callbacks") or []}
    if configurable.get("llm_provider"):
        kwargs["provider"] = configurable["llm_provider"]
    if configurable.get("llm_model"):
        kwargs["model"] = configurable["llm_model"]
    return kwargs


def resolve_via_plan(
    criterion: dict[str, Any],
    plan_entry: dict[str, Any],
    worktree_path: Path,
    config: RunnableConfig,
) -> Optional[dict[str, Any]]:
    method = plan_entry.get("method")
    if method == "run-script":
        return _run_script(criterion, plan_entry, worktree_path)
    if method in _NARROW_FILE_METHODS:
        return _narrow_file_check(criterion, plan_entry, worktree_path, config)
    return None


def _run_script(
    criterion: dict[str, Any], plan_entry: dict[str, Any], worktree_path: Path
) -> Optional[dict[str, Any]]:
    script = plan_entry.get("script")
    if not script:
        # method=run-script with no actual script to run -- nothing to
        # execute, so this criterion still needs a full pass rather than
        # a fabricated verdict.
        return None

    from .runtime_guardrails import mode, RuntimeGuardViolation
    if mode() == "strict":
        raise RuntimeGuardViolation("strict mode forbids evaluation-plan shell=True scripts; use approved deterministic tools")
    result = subprocess.run(
        script, shell=True, cwd=worktree_path, capture_output=True, text=True,
    )
    passed = result.returncode == 0
    output = (result.stdout + result.stderr).strip()
    reason = (
        output[:2000] if output
        else ("script exited 0" if passed else f"script exited {result.returncode}")
    )
    return {
        "acceptance_criterion_id": criterion["id"],
        "persona_id": criterion["persona_id"],
        "grading_provider": "plan-executor:run-script",
        "pass": passed,
        "score": 1.0 if passed else 0.0,
        "reason": reason,
    }


def _narrow_file_check(
    criterion: dict[str, Any],
    plan_entry: dict[str, Any],
    worktree_path: Path,
    config: RunnableConfig,
) -> Optional[dict[str, Any]]:
    location = plan_entry.get("location")
    if not location:
        return None
    file_text = git_ops.read_worktree_file(worktree_path, location)
    if file_text is None:
        # location doesn't resolve to a real file in this worktree --
        # don't fabricate a verdict against content that was never read.
        return None

    llm = get_llm(**_llm_kwargs(config))
    prompt = PLAN_FILE_CHECK.format(
        requirement=criterion["statement"],
        verification_notes=plan_entry.get("verification_notes", ""),
        location=location,
        file_text=file_text[:20000],
    )
    try:
        parsed = call_json(llm, prompt)
        passed = bool(parsed["pass"])
        reason = str(parsed.get("reason", ""))
    except (ValueError, KeyError, TypeError):
        # A malformed narrow-check response falls through to a full
        # agentic pass rather than being trusted as a pass or a fail --
        # same "don't guess" rule as everywhere else in this module.
        return None

    method = plan_entry.get("method") or "unknown"
    return {
        "acceptance_criterion_id": criterion["id"],
        "persona_id": criterion["persona_id"],
        "grading_provider": f"plan-executor:{method}",
        "pass": passed,
        "score": 1.0 if passed else 0.0,
        "reason": reason,
    }
