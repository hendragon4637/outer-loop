"""
The Rubric Renderer -- deterministic, NOT an LLM prompt (blueprint §3).

Turns a task_spec's acceptance_criteria into a promptfoo config using the
`agent-rubric` assertion type: one test per criterion, each assertion's
`value` is the criterion's already-persona-framed statement verbatim (the
Elicitation Agent and the Spec-Delta Translator are responsible for that
framing -- this module never re-derives it), wrapped with a fixed
instruction naming what's already set up and where to look instead of
scanning for it (see INSTRUCTION_TEMPLATE / LIVE_ARTIFACT_INSTRUCTION_
TEMPLATE below).

Structural shape (top-level `description` + `prompts` + `providers` +
`tests[]`, each test's real grading provider nested inside its own
`assert[].provider` rather than declared as the config's top-level
provider, `providers: [echo]` as the required-but-unused top-level
responder) follows a validated reference promptfoo config -- the
run_promptfoo_eval/_parse_promptfoo_output side (evaluation_runner.py)
still reads `vars.criterion_id` / `vars.persona_id` off each test result,
so those two vars are load-bearing and must not be renamed or dropped;
`requirement` is the new var the `prompts`/`assert.value` templates
interpolate.

Default grading provider is opencode:sdk, full access against the run's own
worktree (evaluation needs to actually run/use the artifact, not just
read it). Swap `provider_id` for another SDK id if that's what's configured/credentialed.

Two instruction templates, for two different situations evaluate()/
evaluate_northstar() route criteria into:

  - INSTRUCTION_TEMPLATE (default/batched): everything that isn't
    use-live-artifact -- read-code/read-output-file/run-script fell
    through plan_executor, or no plan exists at all. The environment is
    installed; nothing needs to be brought up or torn down.
  - LIVE_ARTIFACT_INSTRUCTION_TEMPLATE: one criterion, evaluated fully
    in isolation -- outer_loop has already started a fresh instance of
    the live artifact for this one check (git_ops.start_live_artifact),
    confirmed it's ready (git_ops.wait_live_artifact_ready), and will
    tear it down again the moment this one promptfoo call returns
    (git_ops.stop_live_artifact). The agent is told not to bring
    anything up or down itself -- see the module docstring in
    northstar_graph.py / nodes.evaluate() for why that isolation has to
    happen outside any single promptfoo eval invocation, not inside one.

Both templates point at EVAL_CONTEXT.md rather than AGENTS.md as the
primary thing to read first -- see render_eval_context's docstring for
why: AGENTS.md is the coding session's own file (whatever methodology
drives the inner-loop harness turn to turn reads and rewrites it as part
of actually building the thing), so anything outer_loop's own machinery
depends on deterministically has no business living there. EVAL_CONTEXT.md
is outer_loop-generated, inside the reserved `.outer_loop/` directory the
inner-loop harness is already forbidden from touching, and exists
specifically to save a fresh grading session from re-scanning the whole
repo before it can even start checking anything -- see render_eval_context.
AGENTS.md is still worth reading for genuine project narrative the digest
won't capture (why something is built the way it is, not just what's
there), just no longer the deterministic contract-bearing file.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

import yaml

# Rendered into both the top-level `prompts` entry and every assertion's
# `value`, so whichever one a given promptfoo/agent-rubric version actually
# consults, the instruction is there either way.
#
# Deliberately does NOT ask the grading agent to figure out how to set up
# the project -- that used to be implicit ("read AGENTS.md and work it
# out"), which meant every criterion's own agent session could converge on
# a different (or no) bootstrap, making evaluation itself flaky for
# reasons that had nothing to do with the code under test. As of the
# install-target contract (see outer_loop_inner_loop_harness_prompt.md),
# `make install` has already been run once, deterministically, by
# outer_loop itself, before this agent is ever spawned (nodes.
# check_precondition for a run, northstar_graph.prepare_audit_environment
# for an audit).
#
# Likewise, this is deliberately explicit about NOT re-scanning the repo:
# a fresh grading session's own directory walk + file-by-file reading was
# observed eating most of a session's wall-clock before any real
# verification started. EVAL_CONTEXT.md (see render_eval_context) is
# generated once, deterministically, at the same environment-prep step as
# `make install`, precisely so this instruction can tell the agent to
# trust it instead of re-deriving the same thing itself every single time.
INSTRUCTION_TEMPLATE = (
    "This project's environment is already installed -- outer-loop ran "
    "`make install` once, deterministically, before this session started. "
    "Do not re-run it or assume it's still missing. Read "
    ".outer_loop/EVAL_CONTEXT.md first -- it's a pre-generated digest of "
    "this entire repository, produced deterministically by outer-loop "
    "before this session started. Do not re-scan the repo yourself (no "
    "need to walk directories or read files one by one to get oriented) "
    "-- the digest already has that. Only open an individual file "
    "directly, or run a command, when verifying this specific requirement "
    "needs to execute something or inspect behavior the digest can't "
    "show (e.g. `make run` / `make test`, as defined in this project's "
    "own Makefile). AGENTS.md, if you need more project narrative than "
    "the digest gives you, is a secondary source -- written by whatever "
    "session built this project, not by outer-loop, so treat it as "
    "useful context rather than a contract. Then verify:\n\n{{requirement}}"
)

# Used only for criteria an evaluation plan marked method="use-live-
# artifact", one criterion per promptfoo call (see nodes.evaluate() /
# northstar_graph.evaluate_northstar()'s live-artifact loop) -- never
# batched alongside other criteria, since the whole point of this template
# is that outer_loop has already brought up one specific, freshly-isolated
# instance of the artifact just for this one check, and will tear it down
# the moment this call returns.
LIVE_ARTIFACT_INSTRUCTION_TEMPLATE = (
    "This project's environment is already installed, and the live "
    "artifact this criterion needs is already running -- outer-loop "
    "started it (`make run`) and confirmed it's ready (`make ready`) "
    "before this session began, as a fresh instance started just for this "
    "one check. Do not run `make install` or `make run` yourself, and do "
    "not try to stop or restart it -- outer-loop owns its whole "
    "lifecycle and will tear it down the moment this session ends. Read "
    ".outer_loop/EVAL_CONTEXT.md for a pre-generated digest of this "
    "repository (don't re-scan the repo yourself), and "
    ".outer_loop/LIVE_ARTIFACT.md for exactly how to reach the running "
    "artifact and any investigation notes for this specific check. Then "
    "verify, by actually using the live artifact the way the persona "
    "would:\n\n{{requirement}}"
)


def _short(text: str, limit: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _lessons_suffix(block: str) -> str:
    """Lessons are plain text appended after the template; braces are neutralised
    so a lesson can never be read as a promptfoo template variable."""
    if not block:
        return ""
    return "\n\n" + block.replace("{", "(").replace("}", ")")


def lessons_for_criteria(config: Any, worktree_path: Path, criteria: list[dict]) -> dict[str, str]:
    """Rendered lessons per criterion for the promptfoo path. Off unless
    OUTER_LOOP_INJECT_LESSONS=1 (lessons only reach production prompts once
    the operator has turned them on); only `active` judge-consumer lessons
    can ever appear (policy_lifecycle.lessons_for_judge)."""
    import os

    if os.environ.get("OUTER_LOOP_INJECT_LESSONS", "0").lower() not in ("1", "true", "yes"):
        return {}
    from . import policy_lifecycle

    base_dir = Path(((config or {}).get("configurable") or {}).get("base_dir", "."))
    project_id = Path(worktree_path).parent.name
    out: dict[str, str] = {}
    for c in criteria:
        block = policy_lifecycle.render_lessons(policy_lifecycle.lessons_for_judge(base_dir, project_id, query=c.get("statement", "")))
        if block:
            out[c["id"]] = block
    return out


def render_promptfoo_config(
    acceptance_criteria: list[dict],
    worktree_path: Path,
    *,
    task_spec_id: str = "",
    objective_summary: str = "",
    provider_id: str = "opencode:sdk",
    instruction_template: str = INSTRUCTION_TEMPLATE,
    lessons: Optional[dict[str, str]] = None,
    agent: Optional[str] = None,
) -> str:
    """`lessons` (Level 7, Gate 2) maps criterion id -> a rendered lessons
    block (policy_lifecycle.render_lessons) appended to that criterion's
    rubric; see lessons_for_criteria. None/empty leaves every rubric as before.

    `instruction_template` defaults to the batched INSTRUCTION_TEMPLATE;
    the live-artifact loop in evaluate()/evaluate_northstar() passes
    LIVE_ARTIFACT_INSTRUCTION_TEMPLATE instead, always with a single-
    criterion `acceptance_criteria` list -- see that template's own
    docstring for why it's never batched with anything else.

    `agent`, if given, is passed straight through to the provider config
    as `"agent": agent` -- naming one of the custom opencode agents
    defined in opencode/opencode.json (see eval-run / eval-northstar)
    instead of leaving the SDK provider to fall back to opencode's own
    default agent. Left unset (None), no `agent` key is added at all,
    which is the prior behavior -- callers that don't pass one (tests,
    scenarios/_harness.py's fake) are unaffected. Whether promptfoo's
    opencode:sdk provider actually honors this key the way the CLI's own
    `--agent` flag does, and whether it resolves the named agent via the
    same OPENCODE_CONFIG env var the CLI path uses (see
    evaluation_runner.run_promptfoo_eval), is not verifiable from this
    environment -- there's no live opencode+promptfoo install here to
    check against. If it turns out not to be honored, this is a silent
    no-op rather than an error: grading still runs, just against
    whatever default agent the SDK provider picks on its own."""
    provider_config = {
        "working_dir": str(worktree_path),
        # "danger-full-access" + "never" mean this
        # grading agent is told, at the SDK level, that
        # it has no restriction and nothing to ask
        # permission for -- it has always been fully
        # unattended, same as everything else in this
        # call. That makes the OS-level sandbox this
        # subprocess call now runs under
        # (sandbox.GRADER_READONLY -- see
        # evaluation_runner.run_promptfoo_eval) the
        # *only* real enforcement of "grading doesn't
        # get to mutate the worktree it's grading": it
        # denies writes at the kernel boundary
        # regardless of what this SDK config tells the
        # agent it's allowed to do, so this setting
        # doesn't need to change for that guarantee to
        # hold.
        "sandbox_mode": "danger-full-access",
        "approval_policy": "never",
    }
    if agent:
        # Named opencode agent (eval-run / eval-northstar, see
        # opencode/opencode.json) instead of whatever the SDK provider
        # falls back to on its own. See this function's own docstring for
        # the caveat on whether this is actually honored end to end.
        provider_config["agent"] = agent

    tests = [
        {
            "description": f"{c['persona_id']} / {c['id']}",
            "vars": {
                # Load-bearing: evaluation_runner._parse_promptfoo_output
                # reads these two straight off each result's `vars`.
                "persona_id": c["persona_id"],
                "criterion_id": c["id"],
                "requirement": c["statement"],
            },
            "metadata": {"check_id": c["id"], "classification": c["classification"]},
            "assert": [
                {
                    "type": "agent-rubric",
                    "metric": c["id"],
                    "threshold": 1,
                    "value": instruction_template + _lessons_suffix((lessons or {}).get(c["id"], "")),
                    "provider": {
                        "id": provider_id,
                        "config": provider_config,
                    },
                }
            ],
        }
        for c in acceptance_criteria
    ]

    description = f"{task_spec_id} @ rubric:v1" if task_spec_id else "rubric:v1"
    if objective_summary:
        description += f" — {_short(objective_summary)}"

    config = {
        "description": description,
        "prompts": [instruction_template],
        "providers": ["echo"],
        "tests": tests,
    }
    return yaml.safe_dump(config, sort_keys=False, default_flow_style=False, allow_unicode=True)


def render_eval_context(digest: str) -> str:
    """Wraps a raw repomix digest (git_ops.generate_repo_digest's return
    value) with a short header explaining what this file is and reminding
    the reader not to re-derive it themselves -- written once per
    worktree, at the same environment-prep step that runs `make install`
    (nodes.check_precondition / northstar_graph.prepare_audit_environment),
    under `.outer_loop/EVAL_CONTEXT.md`. Static for the whole evaluation
    pass: the digest reflects the exact commit being graded, and nothing
    about grading changes that commit, so there's no staleness window to
    worry about between generation and use.

    Deliberately a separate file from AGENTS.md -- see this module's
    docstring for why sharing a file the coding session itself reads and
    rewrites would make outer_loop's own deterministic content fragile."""
    header = (
        "# EVAL_CONTEXT.md\n\n"
        "Generated once, deterministically, by outer-loop (via `repomix`) "
        "right after `make install` -- not written or edited by whatever "
        "built this project. This is a digest of this repository's tracked "
        "content as of the exact commit being evaluated. Trust it instead "
        "of re-scanning the repo yourself: don't walk directories or open "
        "files one by one just to get oriented -- only open a specific "
        "file directly, or run a command, when a requirement needs you to "
        "execute something or inspect behavior this digest can't show.\n\n"
        "---\n\n"
    )
    return header + digest


def render_live_artifact_context(
    connection_info: str, location: str = "", verification_notes: str = ""
) -> str:
    """Written fresh, immediately before each use-live-artifact
    criterion's own single-criterion promptfoo call, under
    `.outer_loop/LIVE_ARTIFACT.md` -- separate from EVAL_CONTEXT.md
    (which stays static for the whole pass) because this content is
    scoped to one specific, freshly-started instance of the artifact and
    one specific criterion's own investigation notes, re-generated every
    time the live-artifact loop restarts the artifact for the next
    criterion.

    `connection_info` is `make ready`'s own captured stdout (see git_ops.
    wait_live_artifact_ready) -- the deterministic "how do I reach this"
    signal, sourced from the project's own Makefile rather than guessed
    or hardcoded by outer_loop. `location`/`verification_notes` are
    optional and come from that criterion's compiled EvaluationPlan entry
    (EvaluationPlanCriterion.location / .verification_notes) -- the human-
    steered investigation stage already captured "how to bring it up and
    what to do once it's up" for exactly this purpose; passed through
    here rather than re-derived."""
    parts = [
        "# LIVE_ARTIFACT.md\n\n"
        "The live artifact for this one check is already running, started "
        "and confirmed ready by outer-loop just before this session began. "
        "Do not start, stop, or restart it yourself.\n\n"
        "## How to reach it\n\n"
        "Captured from `make ready`'s own output:\n\n"
        f"```\n{connection_info}\n```\n"
    ]
    if location or verification_notes:
        parts.append("\n## Investigation notes for this check\n\n")
        if location:
            parts.append(f"Where: {location}\n\n")
        if verification_notes:
            parts.append(f"{verification_notes}\n")
    return "".join(parts)
