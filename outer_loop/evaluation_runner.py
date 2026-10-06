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

# Same opencode.json harness_supervisor._opencode_env() points OPENCODE_CONFIG
# at for the CLI spawns (inner-loop-auto / eval-plan-auto-run / eval-plan-
# auto-northstar / elicitation-auto) -- defines eval-run/eval-northstar too.
# Computed independently here rather than imported from harness_supervisor
# (same decoupling convention plan_executor.py's own module docstring
# states for its duplicated _llm_kwargs helper: small enough to keep this
# module decoupled rather than reaching across for a one-liner, even
# though nothing here would actually create a circular import).
#
# `opencode run --dir <worktree>` (the CLI path) resolves this env var
# against the given --dir; whether promptfoo's opencode:sdk provider
# (the path this module spawns) resolves OPENCODE_CONFIG the same way,
# and whether it composes cleanly with the per-eval OPENCODE_WORKTREE_CONFIG
# this function also writes into the worktree root below (a *different*
# opencode.json, discovered by cwd rather than pointed at by this env
# var, used only to pin the grading model) rather than one silently
# overriding the other, is not verifiable from this environment -- no
# live opencode+promptfoo install to check the actual merge/precedence
# against. If it isn't honored, this is a silent no-op: grading still
# runs, just without the eval-run/eval-northstar agent identity applied.
_OUTER_LOOP_OPENCODE_CONFIG = Path(__file__).parent / "opencode" / "opencode.json"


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
    """`env`, if given, is merged over this process's own environment
    before spawning `promptfoo` -- see git_ops.load_project_env for
    where a project's own secrets come from. promptfoo itself, and
    whatever coding-agent SDK it spawns per agent-rubric assertion,
    inherit this same merged environment (subprocess env is inherited
    down the whole process tree), so this is the one place API keys/etc.
    for the evaluated project actually need to be injected -- nothing
    about the disposable worktree itself needs to carry them."""
    config_path = worktree_path / OUTER_LOOP_DIR / "promptfoo.config.yaml"
    result_path = worktree_path / OUTER_LOOP_DIR / "_eval_result.json"
    cmd = [
        "promptfoo", "eval",
        "-c", str(config_path),
        "-o", str(result_path),
        "--no-cache",
        "--max-concurrency", "1",
        "--verbose",
    ]
    # promptfoo (an external process) must write its -o result into
    # .outer_loop/, which the tamper guard otherwise keeps read-only --
    # lift the guard around the run itself. Keys reach promptfoo through
    # inherited os.environ (populated from .env at package import), plus
    # debug logging for grading diagnosis.
    opencode_json = worktree_path / "opencode.json"
    managed = not opencode_json.exists()
    # Unique tag for this eval's spawned servers (see _sweep_eval_servers).
    # Inherited through promptfoo into every `opencode serve` it starts.
    eval_id = uuid.uuid4().hex
    # Grading-tolerance defaults (ms): agent-rubric grades routinely run
    # minutes; promptfoo's own defaults would cut them off mid-reasoning.
    # Layered under os.environ so shell exports win; project `env` wins
    # over both. Nothing here mutates this process's own environment.
    eval_env = {
        "PROMPTFOO_EVAL_TIMEOUT_MS": "1800000",  # 30 min per step/grade
        "PROMPTFOO_MAX_EVAL_TIME_MS": "7200000",  # 2 h whole-run ceiling
        "PROMPTFOO_SCHEDULER_QUEUE_TIMEOUT_MS": "0",  # disable queue timeout
        **os.environ,
        **(env or {}),
        "LOG_LEVEL": "debug",
        _EVAL_ID_ENV_VAR: eval_id,
    }
    if _OUTER_LOOP_OPENCODE_CONFIG.exists():
        # Lets the opencode:sdk provider resolve eval-run/eval-northstar
        # (see rubric_renderer.render_promptfoo_config's `agent` param and
        # this module's own comment above _OUTER_LOOP_OPENCODE_CONFIG for
        # the caveat on whether the SDK path actually honors this the same
        # way the CLI --dir path does). After **os.environ/**(env or {})
        # so a project's own env can't accidentally shadow it, and set
        # unconditionally rather than only when `agent` was requested --
        # cheap, and no downside if the config just isn't consulted.
        eval_env["OPENCODE_CONFIG"] = str(_OUTER_LOOP_OPENCODE_CONFIG.resolve())
    try:
        if managed:
            opencode_json.write_text(json.dumps(OPENCODE_WORKTREE_CONFIG, indent=2) + "\n")
        with _writable_outer_loop_dir(worktree_path):
            proc = subprocess.run(
                cmd,
                cwd=worktree_path,
                check=False,
                env=eval_env,
            )
    finally:
        if managed and opencode_json.exists():
            opencode_json.unlink()
        _sweep_eval_servers(eval_id)
    # promptfoo exits 0 on all-pass, 100 when tests fail -- both mean a
    # valid result file to parse (failures route to spec-delta, not crash).
    # Anything else (1 = operational error) still raises.
    if proc.returncode not in (0, 100):
        raise subprocess.CalledProcessError(proc.returncode, proc.args)
    if not result_path.exists():
        raise FileNotFoundError(
            f"promptfoo exited {proc.returncode} but wrote no result file "
            f"at {result_path}"
        )
    raw = json.loads(result_path.read_text())
    return _parse_promptfoo_output(raw)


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
