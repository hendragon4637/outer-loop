"""
Scenario 1: a README quick-start -- the static-content case. Matches the
Blueprint's §6 "Domain 1" worked example exactly.

North star: a new user can self-install from the README alone. One
persona, one criterion, deliberately minimal so the whole cycle -- one
failed attempt, one fix, promotion -- stays well inside ten minutes.

Run:  python -m outer_loop.scenarios.scenario_1_readme_quickstart
North star + elicitation are manual now, drafted in the separate
backlog-drafting graph (NORTH_STAR/PERSONAS/ELICITATION_OUTPUT below
stand in for what a human would produce across the two backlog-drafting
Claude Desktop chats) and need no credential. v1 is deliberately broken,
though, so the spec-delta retry it triggers is a real LLM call -- needs
a real ANTHROPIC_API_KEY (or whatever OUTER_LOOP_PROVIDER points at).
Evaluation itself is faked -- see _judge() below -- so no
promptfoo/codex-sdk setup is needed to run this.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ._harness import run_scenario

NORTH_STAR = "A new user can self-install from the README alone, without pinging anyone."

PERSONAS = [
    {
        "id": "persona-new-user",
        "name": "First-time visitor",
        "role": "new user encountering this repo for the first time",
        "disposition": "skims quickly, low patience for setup friction",
    }
]

# Elicitation is a manual step now -- this is what a human would have
# drafted in the await_elicitation chat (Claude Desktop, or however else)
# before calling backlog_graph.supply_elicitation(...). Not a prompt
# output; a fixture.
ELICITATION_OUTPUT = {
    "objective_summary": "A new user can self-install from the README alone.",
    "acceptance_criteria": [
        {
            "id": "ac-1",
            "persona_id": "persona-new-user",
            "statement": (
                "As a new user skimming quickly, verify: the install command "
                "appears within the first screen."
            ),
            "classification": "structural",
        }
    ],
    "confidence": "low",
}

MAKEFILE = (
    "install:\n\t@true\n\n"
    "run:\n\t@cat README.md\n\n"
    "test:\n\t@true\n\n"
    # No live artifact in this scenario -- ready/stop are still required
    # (standardized across every task, not just ones with a live
    # artifact) but trivially no-op here.
    "ready:\n\t@true\n\n"
    "stop:\n\t@true\n"
)
AGENTS_MD = (
    "# AGENTS.md\n\n"
    "This is a project README meant to onboard a new user with zero prior "
    "context. It is a static file -- `make run` just prints it; there is no "
    "running process to interact with. Judge it by reading README.md directly.\n"
)

README_V1 = """## About this project

This tool started as a weekend project to solve a personal annoyance with
image workflows. Over time it grew into something more general-purpose,
picking up a plugin system and a small community of contributors along
the way. We're grateful to everyone who filed issues and sent patches.

## Philosophy

We believe tools should be simple, composable, and boring in the best
sense of the word.

## Getting started

Install with `pip install readme-quickstart-demo`.
"""

README_V2 = """## Install

    pip install readme-quickstart-demo

## About this project

This tool started as a weekend project to solve a personal annoyance with
image workflows. Over time it grew into something more general-purpose.
"""


def write_artifact_v1(worktree_path: Path) -> None:
    (worktree_path / "Makefile").write_text(MAKEFILE)
    (worktree_path / "AGENTS.md").write_text(AGENTS_MD)
    (worktree_path / "README.md").write_text(README_V1)


def write_artifact_v2(worktree_path: Path) -> None:
    (worktree_path / "README.md").write_text(README_V2)


def _judge(worktree_path: Path, env: dict | None = None) -> list[dict]:
    """Stand-in for promptfoo's agent-rubric: actually runs `make run`
    (real subprocess, real Makefile) to get what a grading agent would
    see, then applies a structural check -- does an install command show
    up within the first ~200 characters -- independent of the elicited
    criterion's exact wording, since the check is about placement, not
    phrasing. `env` accepted for signature-compatibility with
    evaluation_runner.run_promptfoo_eval's shape (nodes.py always passes
    it now) -- unused here since this fake never shells out on the
    project's behalf, only reads what the fake harness already
    committed."""
    task_spec = json.loads((worktree_path / ".outer_loop" / "task_spec.json").read_text())
    output = subprocess.run(
        ["make", "run"], cwd=worktree_path, capture_output=True, text=True
    ).stdout
    first_screen = output[:200].lower()
    passed = "install" in first_screen
    findings = []
    for c in task_spec["acceptance_criteria"]:
        findings.append(
            {
                "acceptance_criterion_id": c["id"],
                "persona_id": c["persona_id"],
                "grading_provider": "fake:local-heuristic",
                "pass": passed,
                "score": 1.0 if passed else 0.4,
                "reason": (
                    "Install command appears within the first screen of `make run`'s output."
                    if passed
                    else "`make run`'s output doesn't show an install command within the first ~200 characters."
                ),
            }
        )
    return findings


def main() -> int:
    passed = run_scenario(
        name="README quick-start (static content)",
        project_id="readme-quickstart",
        north_star=NORTH_STAR,
        personas=PERSONAS,
        elicitation_output=ELICITATION_OUTPUT,
        write_artifact_v1=write_artifact_v1,
        write_artifact_v2=write_artifact_v2,
        fake_evaluation_runner=_judge,
    )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
