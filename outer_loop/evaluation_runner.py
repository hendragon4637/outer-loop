"""
Runs .outer_loop/promptfoo.config.yaml and parses the result into
EvaluationFinding dicts. This is the one place that actually shells out
to `promptfoo`, which is what spawns the sandboxed coding-agent SDK
(Codex SDK / Claude Agent SDK / OpenCode SDK) per agent-rubric assertion.

Requires the `promptfoo` CLI on PATH (`npm install -g promptfoo`) and
whatever credentials the configured provider needs (separate from -- and
independent of -- the outer loop's own llm.py provider setup; see the
Blueprint's dependency table).

`run_evaluation` is the injection point: nodes.py takes it from
config["configurable"]["evaluation_runner"], defaulting to
`run_promptfoo_eval` below. Tests/dry-runs/CI substitute a fake that
reads the real files a scenario's fake harness committed into the
worktree and judges them with plain string logic, instead of spawning a
real coding-agent SDK -- see scenarios/_harness.py.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Optional

from .git_ops import OUTER_LOOP_DIR, _writable_outer_loop_dir

# Marker env var tagging opencode servers spawned by one promptfoo run,
# so the post-eval sweep below can tell them apart from the operator's
# own opencode sessions (which never carry it) -- see _sweep_eval_servers.
_EVAL_ID_ENV_VAR = "OUTER_LOOP_EVAL_ID"


def _sweep_eval_servers(eval_id: str, *, grace_seconds: float = 5.0) -> None:
    """SIGTERM (then SIGKILL) any `opencode serve` process carrying this
    run's marker env var. promptfoo is supposed to close the servers it
    spawns, but orphans have been observed after eval end -- without this
    they leak one localhost server per graded test, forever. Only runs
    after the promptfoo parent itself has exited; never touches servers
    without the marker. Best-effort: all errors swallowed."""
    import shutil
    import signal

    if not shutil.which("pgrep"):
        return
    try:
        out = subprocess.run(
            ["pgrep", "-f", "opencode serve"],
            capture_output=True, text=True, timeout=10,
        )
    except Exception:
        return
    targets: list[int] = []
    for line in out.stdout.splitlines():
        try:
            pid = int(line.strip())
        except ValueError:
            continue
        if pid == os.getpid():
            continue
        try:
            with open(f"/proc/{pid}/environ", "rb") as fh:
                env_raw = fh.read()
        except Exception:
            continue  # exited already, or not ours to inspect
        if f"{_EVAL_ID_ENV_VAR}={eval_id}\x00".encode() in env_raw + b"\x00":
            targets.append(pid)
    for pid in targets:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    deadline = time.monotonic() + grace_seconds
    for pid in targets:
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except Exception:
                break  # gone
            time.sleep(0.2)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass


# Grading-model override, managed by the runner: written to the worktree
# root before promptfoo spawns (so the opencode provider picks it up
# instead of the operator's global default) and removed afterwards.
# Never committed, never promoted. If the harness committed its own
# opencode.json (i.e. the product itself needs one), it is left alone.
OPENCODE_WORKTREE_CONFIG = {
    "$schema": "https://opencode.ai/config.json",
    "model": "nvidia/meta/muse-glimmer-30b",
}


def run_promptfoo_eval(worktree_path: Path, env: Optional[dict[str, str]] = None) -> list[dict]:
    """Retired evaluator entrypoint; cannot launch Promptfoo in any mode.

    Historical results remain parseable by _parse_promptfoo_output. Use a
    frozen deterministic evaluation plan or an approved external reviewer.
    """
    from .runtime_guardrails import reject_legacy_llm
    reject_legacy_llm("promptfoo")
    raise RuntimeError("Retired Promptfoo evaluator is unavailable")


def _parse_promptfoo_output(raw: dict) -> list[dict]:
    """Best-effort parse of promptfoo's eval JSON output into our
    EvaluationFinding shape. promptfoo's exact result schema can shift
    between versions -- treat this as the one place to update if a
    version bump changes it, not something nodes.py should ever need to
    know about."""
    findings: list[dict] = []
    results = raw.get("results", {}).get("results", raw.get("results", []))
    for r in results:
        vars_ = r.get("vars", {})
        grading = (r.get("gradingResult") or {})
        component_results = grading.get("componentResults") or [grading]
        for comp in component_results:
            findings.append(
                {
                    "acceptance_criterion_id": vars_.get("criterion_id", "unknown"),
                    "persona_id": vars_.get("persona_id", "unknown"),
                    "grading_provider": r.get("provider", {}).get("id", "unknown"),
                    "pass": bool(comp.get("pass", False)),
                    "score": comp.get("score"),
                    "reason": comp.get("reason", ""),
                }
            )
    return findings
