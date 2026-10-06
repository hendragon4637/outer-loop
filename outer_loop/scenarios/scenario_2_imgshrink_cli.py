"""
Scenario 2: a CLI tool (imgshrink) -- the real-running-program case.
Matches the Blueprint's §6 "Domain 2" worked example exactly.

Same mechanics as scenario 1, deliberately different underneath: the
artifact is a real Python program, so evaluation actually executes it
rather than reading a file. Proves nothing about the outer loop's own
code cares which case it's looking at.

Run:  python -m outer_loop.scenarios.scenario_2_imgshrink_cli
North star + elicitation are manual now, drafted in the separate
backlog-drafting graph (NORTH_STAR/PERSONAS/ELICITATION_OUTPUT below
stand in for what a human would produce across the two backlog-drafting
Claude Desktop chats) and need no credential. v1 is deliberately broken,
though, so the spec-delta retry it triggers is a real LLM call -- needs
a real ANTHROPIC_API_KEY (or whatever OUTER_LOOP_PROVIDER points at).
Evaluation is faked -- see _judge() -- so no promptfoo/codex-sdk setup
is needed.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ._harness import run_scenario

NORTH_STAR = (
    "Ship a command-line image-compression tool a first-time user can operate "
    "successfully without reading the source."
)

PERSONAS = [
    {
        "id": "persona-first-time-dev",
        "name": "First-time CLI user",
        "role": "developer trying this CLI for the first time",
        "disposition": "skims help text, expects an error to name its own fix",
    }
]

# Elicitation is a manual step now -- this is what a human would have
# drafted in the await_elicitation chat (Claude Desktop, or however else)
# before calling backlog_graph.supply_elicitation(...). Not a prompt
# output; a fixture.
ELICITATION_OUTPUT = {
    "objective_summary": (
        "A first-time user gets an actionable error message from a bad input, "
        "not a generic failure."
    ),
    "acceptance_criteria": [
        {
            "id": "ac-1",
            "persona_id": "persona-first-time-dev",
            "statement": (
                "As a first-time CLI user who expects an error to name its own "
                "fix, verify: passing an unsupported file type produces a "
                "message naming the specific problem and the supported "
                "formats, not a generic error."
            ),
            "classification": "structural",
        }
    ],
    "confidence": "low",
}

MAKEFILE = (
    "install:\n\t@true\n\n"
    "run:\n\tpython3 imgshrink.py\n\n"
    "test:\n\t@true\n\n"
    # No live artifact in this scenario either -- see scenario_1's same
    # comment.
    "ready:\n\t@true\n\n"
    "stop:\n\t@true\n"
)
AGENTS_MD = (
    "# AGENTS.md\n\n"
    "A CLI that compresses image files. `make run` starts it interactively; "
    "pass a file path as its first argument, e.g.\n"
    "`python3 imgshrink.py badfile.txt` to test failure behavior. "
    "Read imgshrink.py if you need to see how errors are raised.\n"
)

IMGSHRINK_V1 = '''#!/usr/bin/env python3
"""Deliberately broken: any bad input produces a generic error."""
import sys

SUPPORTED = {".jpg", ".jpeg", ".png"}


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: imgshrink.py <file>")
        sys.exit(1)
    path = sys.argv[1]
    try:
        ext = "." + path.rsplit(".", 1)[-1].lower()
        if ext not in SUPPORTED:
            raise ValueError(path)
        print(f"compressed {path}")
    except Exception:
        print("Error occurred")
        sys.exit(1)


if __name__ == "__main__":
    main()
'''

IMGSHRINK_V2 = '''#!/usr/bin/env python3
"""Fixed: names the specific problem and the fix."""
import sys

SUPPORTED = {".jpg", ".jpeg", ".png"}


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: imgshrink.py <file>")
        sys.exit(1)
    path = sys.argv[1]
    ext = "." + path.rsplit(".", 1)[-1].lower()
    if ext not in SUPPORTED:
        print(f"Unsupported file type: {ext}. Supported: {', '.join(sorted(SUPPORTED))}")
        sys.exit(1)
    print(f"compressed {path}")


if __name__ == "__main__":
    main()
'''


def write_artifact_v1(worktree_path: Path) -> None:
    (worktree_path / "Makefile").write_text(MAKEFILE)
    (worktree_path / "AGENTS.md").write_text(AGENTS_MD)
    (worktree_path / "imgshrink.py").write_text(IMGSHRINK_V1)


def write_artifact_v2(worktree_path: Path) -> None:
    (worktree_path / "imgshrink.py").write_text(IMGSHRINK_V2)


def _judge(worktree_path: Path, env: dict | None = None) -> list[dict]:
    """Stand-in for promptfoo's agent-rubric: actually runs the program
    with a bad file argument -- exactly what AGENTS.md tells a grading
    agent to do -- and checks whether the failure names the specific
    problem, rather than reading source or declaring an interface. `env`
    accepted for signature-compatibility with evaluation_runner.
    run_promptfoo_eval's shape -- unused here, same reasoning as
    scenario_1's own _judge."""
    task_spec = json.loads((worktree_path / ".outer_loop" / "task_spec.json").read_text())
    proc = subprocess.run(
        ["python3", "imgshrink.py", "badfile.txt"],
        cwd=worktree_path,
        capture_output=True,
        text=True,
    )
    output = (proc.stdout + proc.stderr).lower()
    generic_markers = ["error occurred"]
    specific_markers = ["unsupported", ".txt", "supported"]
    passed = any(m in output for m in specific_markers) and not any(m in output for m in generic_markers)
    findings = []
    for c in task_spec["acceptance_criteria"]:
        findings.append(
            {
                "acceptance_criterion_id": c["id"],
                "persona_id": c["persona_id"],
                "grading_provider": "fake:local-heuristic",
                "pass": passed,
                "score": 1.0 if passed else 0.3,
                "reason": (
                    "Error names the unsupported format and lists supported formats."
                    if passed
                    else "Error message is generic -- doesn't name the problem or the fix."
                ),
            }
        )
    return findings


def main() -> int:
    passed = run_scenario(
        name="imgshrink CLI tool (real running program)",
        project_id="imgshrink",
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
