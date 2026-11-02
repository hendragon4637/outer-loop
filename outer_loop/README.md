# outer_loop

LangGraph implementation of the Outer Loop Blueprint, now at v5. Wires
together project/run identity (git worktrees, not a database `projects`
table), a harness-agnostic inner-loop handoff (LangGraph
`interrupt()`/manual resume, no timeout), two manual backlog-drafting
handoffs -- north star and elicitation, same pattern, kept as separate
pauses -- in their own graph ahead of any run, and agentic evaluation
(`promptfoo`'s `agent-rubric` assertion spawning a sandboxed coding-agent
SDK against the real artifact). See `outer-loop-blueprint-v5.html` for
the full spec this implements.

**v5, in one line:** an opt-in, off-by-default `compile_evaluation_plan`
stage (`await_evaluation_plan`) that investigates the artifact once and
maps each acceptance criterion to a cheaper, more direct check than a
full agentic pass -- see "Evaluation plan (opt-in)" below. Nothing about
it changes behavior for a run that doesn't ask for it.

## What changed from v1

If you're coming from the original `outer_loop/` package: there is no
`projects` table and no `artifact_interface` Python callable anymore.
Project identity is a directory (`workspace/<project_id>/`, a real git
repo) and run identity is a git worktree
(`worktrees/<project_id>/run-N/`, one branch per run). The Persona Actor
and the separate Outcome/Process judges are gone, replaced by a single
`evaluate` node that shells out to `promptfoo` and gets back one
pass/fail/score/reason per acceptance criterion. The harness's only
obligation is to commit a `Makefile` (`run`, `test` targets) and an
`AGENTS.md` into the worktree -- there's no `artifact_type`/`locator` to
declare. North star and elicitation are manual now (see the next
section) -- there is no automatic Elicitation Agent LLM call left in this
package, and they no longer live in the per-run graph at all.

## Two graphs: backlog drafting, then a run

There are two separate `StateGraph`s in this package now, in two
separate modules:

- **`backlog_graph.py`** -- runs entirely before any worktree exists.
  Its only job is turning a human's input into a project's north star
  (once, ever) and a pool of drafted, immutable `BacklogEntry` records
  (candidate task specs, not yet selected to run). Its two nodes,
  `await_north_star` and `await_elicitation`, are real `interrupt()`
  pauses from the start -- deliberately kept separate rather than merged
  into one, because they serve different purposes and each produces its
  own file (`north_star.json`, and a `backlog/<id>.json` per drafted
  entry). `await_north_star` is skipped automatically once a project
  already has a north star on file -- it's per-project and reused, not
  redone per task. Concurrent backlog-drafting sessions for the same
  project are fine; there's no locking here, unlike a run.
- **`graph.py`** -- the existing per-run graph, now starting from an
  already-selected backlog entry instead of eliciting anything itself.
  `start_run(..., task_spec_id=...)` cuts the run's worktree, then a new
  deterministic node, `prepare_run` (no interrupt, no LLM), turns that
  backlog entry into the run's `task_spec` v1 and a frozen snapshot of
  the project's current north star + persona pool, before pausing at
  `await_inner_loop` same as before.

Concretely, drafting a backlog entry looks like:

```python
from outer_loop import backlog_graph

bg = backlog_graph.build_backlog_graph(backlog_graph.build_backlog_checkpointer("backlog.db"))
result, config = backlog_graph.start_backlog_draft(bg, project_id="my-project", base_dir=base_dir)
# paused at await_north_star (first time only) or await_elicitation

result = backlog_graph.supply_north_star(bg, config, north_star="...")
# paused at await_elicitation

result = backlog_graph.supply_elicitation(
    bg, config,
    new_personas=[{"id": "persona-x", "name": "...", "role": "...", "disposition": "..."}],
    task_spec_draft={
        "objective_summary": "...",
        "acceptance_criteria": [
            {"id": "ac-1", "persona_id": "persona-x", "statement": "...", "classification": "structural"},
        ],
        "confidence": "low",
    },
)
task_spec_id = result["backlog_entry"]["task_spec_id"]
```

Both `supply_north_star` and `supply_elicitation` validate synchronously
before the graph ever sees the call (same pattern as `resume_run`
already used for `ArtifactSubmission`): a malformed persona, a malformed
task-spec draft, or a draft with no `"structural"` acceptance criterion
all raise `ValueError` immediately rather than surfacing confusingly deep
inside a node, or -- worse -- becoming a backlog entry that would only
fail once a run actually tried to use it.

`backlog_graph.list_backlog(base_dir, project_id)` reads every backlog
entry on file for a project (newest first) -- a human (or a CLI wrapping
this package) uses that to decide which one to hand to `start_run(...,
task_spec_id=...)` next. This applies uniformly to every run, not just
the first one: a calibration-triggered new run (a fresh worktree +
branch, started because production observation disagreed with what
evaluation predicted) is just another backlog-drafting session followed
by another `start_run(...)` call -- there's no separate code path for
"feedback from observation into the next task spec." Whatever a human
decided from that observation (a new persona, a new task spec) is simply
what gets typed into the next `backlog_graph.supply_elicitation(...)`
call, producing a new backlog entry rather than editing an old one.

**`translate_spec_delta` is the one step deliberately left automated.**
Same-run retries (a structural precondition failure, or a failed
evaluation finding, both while a run is already paused mid-harness-cycle)
still call the Spec-Delta Translator LLM directly and loop back to
`await_inner_loop` without any human in that step -- that's what makes
the retry loop fast. It's the only node left, in either graph, that still
calls an LLM on its own initiative.

(Superseded by Gate 0: rails.py now enforces one active run per project, a WIP cap, dedup, a circuit breaker and budgets -- see env.gates.example.) There was no enforced one-active-run-per-project guard before that -- still a
design recommendation, not code, unrelated to this change. There is also,
deliberately, no such guard on backlog drafting: concurrent drafting
sessions for the same project don't touch a worktree and don't conflict.

## Determinism, and where validation fits

The graph topology is fixed at build time (see `graph.py`) -- every edge
is either a plain LangGraph edge or a router function branching on a
typed field of state (`precondition_status`, `all(f["pass"] for f in
findings)`, ...). No node ever asks an LLM which node runs next. What an
agentic node (`translate_spec_delta`, `evaluate`) *can* influence is the
**value** a router reads -- so the enforcement point is making sure that
value is always schema-valid before a router touches it, never a raw,
untyped dict straight off an LLM call or a spawned grading agent.

Concretely: `translate_spec_delta` calls `llm.call_json_validated(...)`,
which parses the model's JSON and constructs `state.ElicitationOutput`
from it -- on a parse or schema failure it retries once with the error
fed back to the model, and raises `InvalidAgenticOutput` if the second
attempt still doesn't validate; the node catches it and turns it into an
escalation (`spec_delta_output_invalid`) rather than letting it reach a
router as an uncaught exception. `evaluate` does the same for the
(possibly external) evaluation runner's output, validating each item
against `state.EvaluationFinding` (`evaluation_output_invalid` on
failure). The manual handoffs -- `backlog_graph.supply_north_star(...)`,
`backlog_graph.supply_elicitation(...)`, and `graph.resume_run(...)` --
validate their bundle/submission synchronously, before either graph ever
sees them: those are caller mistakes, not agentic failures, so they raise
`ValueError` immediately instead of becoming an in-graph escalation.
`prepare_run`, the one node standing between them, is pure code reading
already-validated files -- there's nothing left there to validate.

## Where outer-loop artifacts live

Project-level artifacts -- the north star (`north_star.json`), the
persona pool (`personas.json`), every drafted backlog entry
(`backlog/<task_spec_id>.json`), and every logged observation
(`observations/<observation_id>.json`, see "Feeding production signal
back in" below) -- are committed straight to `master` in
`workspace/<project_id>/.outer_loop/`, via `backlog_nodes.py`'s (and, for
observations, `backlog_graph.log_observation`'s) calls to the same
`git_ops.write_and_commit_outer_loop_files` writer the per-run graph uses.
Run-scoped artifacts -- the north star/persona-pool snapshot
this run started with (`run_meta.json`), each `task_spec.json` /
`promptfoo.config.yaml` version, the operator's `submission.json` at
each resume, `evaluation_findings.json`, and the terminal
`escalation.json`/`outcome.json` -- are written the same way, but into
`.outer_loop/` in that run's own worktree. There's no separate artifacts
table, at either level. The reasoning: these are exactly the things
`.outer_loop/`'s tamper guard already protects (for the run-scoped ones;
no harness ever touches a project workspace, so that guard isn't wired up
for the project-level ones -- see `git_ops.py`'s module docstring) and
`git log`/`git diff` already make inspectable and diffable, so a second
store would just be a second place for the record to drift from the
first. A `TaskSpec`'s `backlog_id` field traces it back to the backlog
entry it was selected from.

The LangGraph SQLite checkpointer (`build_checkpointer` /
`backlog_graph.build_backlog_checkpointer`) is a different thing and
keeps a different job, for both graphs: it's the durability mechanism
that makes `interrupt()`/`Command(resume=...)` survive a process
restart, not a human- or tool-facing record. It's fine for it to also
hold a copy of this same state (LangGraph requires that), but
`.outer_loop/` in git is the source of truth an operator or another tool
should actually read.

## Checking status

`outer_loop.get_status(graph, config)` (see `status.py`) is read-only
introspection over the per-run graph's `graph.get_state(config)`: it
tells you the current node (or that the run finished), a plain-language
description, and -- if anything -- the one legitimate way to move it
forward. This graph has exactly two manual trigger points --
`await_inner_loop` (`resume_run(...)`), always, and `await_evaluation_plan`
(`resume_evaluation_plan(...)`), only on a run started with
`enable_evaluation_plan=True` (see "Evaluation plan (opt-in)" below) --
`prepare_run` is deterministic and never pauses. `outer_loop.describe_status(status)`
turns that into one human-readable line:

```python
status = outer_loop.get_status(g, config)
print(outer_loop.describe_status(status))
# "my-project/run-1: paused at await_inner_loop (task_spec v2) --
#  waiting on the harness at .../worktrees/my-project/run-1,
#  then resume_run(graph, config, submission)"
```

`outer_loop.get_backlog_status(graph, config)` /
`outer_loop.describe_backlog_status(status)` are the same idea for a
backlog-drafting session -- its two manual trigger points are
`await_north_star` (`backlog_graph.supply_north_star(...)`) and
`await_elicitation` (`backlog_graph.supply_elicitation(...)`).

Both work from a fresh process too -- they only need a checkpointer built
from the same db path and the same `config` (which carries `thread_id`),
not anything held in memory from `start_run`/`start_backlog_draft`.

## Evaluation plan (opt-in)

By default, `evaluate` always spawns a full sandboxed coding-agent
harness (via `promptfoo`'s `agent-rubric`) for every acceptance
criterion -- exactly the v3/v4 behavior, unchanged. Pass
`enable_evaluation_plan=True` to `start_run(...)` (or `--enable-
evaluation-plan` on `outer-loop run start`) to opt a run into one more
pause, `await_evaluation_plan`, right after `check_precondition` passes
and before `evaluate`:

```python
result, config = outer_loop.start_run(
    g, project_id="my-project", run_number=1, base_dir=base_dir,
    task_spec_id=task_spec_id, enable_evaluation_plan=True,
)
# ... after the inner loop is resumed and the precondition passes,
#     paused at await_evaluation_plan instead of straight at evaluate ...

result = outer_loop.resume_evaluation_plan(g, config, {
    "source_commit": "<HEAD of the worktree>",
    "criteria": [
        {
            "check_id": "ac-1",
            "location": "README.md, first screen",
            "method": "read-output-file",
            "verification_notes": "make run just cats README.md -- check "
                "whether \"install\" appears in the first ~200 characters.",
        },
    ],
})
```

A harness (or a human) investigates the real, now-existing artifact once
and maps each acceptance criterion (`check_id`, matching an
`acceptance_criteria[].id` from `task_spec.json`) to one of four
`method`s -- see `outer_loop_evaluation_plan_harness_prompt.md` for the
prompt this is designed to be driven by, and `state.EvaluationPlan` /
`state.EvaluationPlanCriterion` for the validated shape:

- **`run-script`** -- `plan_executor` runs the plan entry's `script` as a
  subprocess in the worktree; exit code 0 is a pass. No LLM call at all.
- **`read-code`** / **`read-output-file`** -- `plan_executor` reads just
  the file at `location` and puts one narrow, non-agentic LLM call to it
  (`prompts.PLAN_FILE_CHECK`) -- no tools, no access to the rest of the
  worktree.
- **`use-live-artifact`** -- always falls through to a full `agent-rubric`
  pass, same as today.

Only whatever a plan entry didn't resolve -- a `use-live-artifact`
criterion, a criterion with no plan entry, or a narrow check that came
back malformed -- goes through the full agentic pass; `evaluate` renders
a `promptfoo.config.yaml` scoped to just that remainder, at
evaluate-time, instead of the eager whole-criteria-set render
`prepare_run` does when the plan stage is off. `plan_executor` never
guesses: anything it can't resolve confidently returns `None` and falls
back rather than fabricating a verdict. `resume_evaluation_plan(...)` is
deliberately a separate function from `resume_run(...)` (not a
generalization of it) since it validates a differently-shaped payload;
`outer_loop.pending_interrupt(result)` returns whichever interrupt
payload is currently pending, tagged with a `"stage"` key, for a caller
that needs to tell the two apart without guessing from shape.

Off by default, on request, and inert until you ask for it -- neither
`scenarios/` demo enables it, so both keep exercising the plain v3/v4
path.

## Install

```bash
pip install -e .          # from repository root (contains pyproject.toml)
                           # installs the package AND the `outer-loop` CLI
# real evaluation (optional -- scenarios/ work without this):
npm install -g promptfoo
```

Set `ANTHROPIC_API_KEY` (or `OUTER_LOOP_PROVIDER`/`OUTER_LOOP_MODEL` plus
whichever provider key that implies -- see `llm.py`). If you'll run real
evaluation via `promptfoo`, that also needs its own grading-agent SDK
credentials, independent of the above (see `evaluation_runner.py`).

## Command line

`pip install -e .` gives you an `outer-loop` command (see `cli.py`) --
every entrypoint in this README also exists as a subcommand, so day-to-day
use doesn't need a Python script at all:

```bash
outer-loop init my-project
outer-loop draft start my-project                    # -> draft_id
outer-loop draft north-star <draft_id> --text "..."
outer-loop draft elicit <draft_id> --file elicitation.json
outer-loop backlog list my-project
outer-loop backlog kanban my-project                 # todo / in_progress / done / failed
outer-loop observation log my-project --summary "..." --run my-project/run-1
outer-loop observation list my-project
outer-loop run start my-project <task_spec_id>        # -> worktree_path
outer-loop run start my-project <task_spec_id> --disable-evaluation-plan  # opt out (eval-plan is on by default)
outer-loop run resume my-project 1 --harness-used claude-code --gate passed
outer-loop run submit-evaluation-plan my-project 1 --file plan.json  # only if opted in
outer-loop run status my-project 1
outer-loop draft status <draft_id>
outer-loop golden capture my-project 1               # -> .outer_loop/golden/<case_id>.json
outer-loop northstar edit my-project --file north-star.json
outer-loop northstar audit-start my-project          # -> audit_id
outer-loop findings review-run my-project 1 --criterion ac-1 --pass --verdict agree
outer-loop calibration run my-project 1 --persona-id persona-1  # agreement_score + kappa
outer-loop calibration list my-project
outer-loop northstar project-score my-project        # audit pass-rate + every calibration cycle, side by side
```

`outer-loop --help` (and `--help` on any subcommand) is the authoritative
reference. `--base-dir` on every command defaults to `$OUTER_LOOP_BASE_DIR`,
falling back to `./outer-loop-home`. `run resume` fills in `commit_sha`
(HEAD of the worktree) and `submitted_at` automatically when not given;
`run start` fills in `run_number` (one past the highest existing `run-N`
for that project) the same way. Every command is a thin wrapper -- no
logic lives in `cli.py` that isn't already in `graph.py` /
`backlog_graph.py` / `status.py` / `golden.py`; the Python API below is
still there for scripting, custom `evaluation_runner`s, or embedding this
in another tool, but nothing about it is now the *only* way in.

## Capturing golden cases

`outer-loop golden capture <project_id> <run_number>` writes one
`GoldenCase` -- that run's own final `task_spec` plus the evaluation
findings it actually produced -- to
`workspace/<project_id>/.outer_loop/golden/<case_id>.json`, committed the
same way everything else under a project's `.outer_loop/` is. It's the
smallest real slice of `outer_loop_golden_set_design.md`'s proposal (see
`golden.py`); there's deliberately no `outer-loop golden run` yet to
score a captured suite against a candidate evaluator -- that needs real
cases to exist first, which is exactly what this command produces.

Any promoted run qualifies. An escalated run only qualifies if its
escalation still carries a real, per-criterion verdict -- concretely,
only `stylistic_only_spec_delta` today. An escalation like
`outer_loop_directory_tamper`, `spec_delta_output_invalid`, or
`evaluation_output_invalid` never got a clean evaluation pass to encode a
verdict from, so `golden capture` refuses those outright rather than
guessing at a golden answer that doesn't exist -- see `golden.py`'s
docstring for the reasoning, and
`outer_loop_golden_set_design.md`'s "Escalated-run eligibility" section
for the design question this decision answers.

```bash
outer-loop golden capture my-project 1
outer-loop golden capture my-project 2 --case-id golden-my-project-checkout-fix
outer-loop golden capture my-project 1 --correction "ac-2:fail:actually broke deep-linking, evaluator missed it"
```

`--correction "<criterion_id>:<pass|fail>:<reason>"` (repeatable) records
a human's disagreement with what the evaluator said for one criterion --
the false-positive/false-negative case from the design doc's §7.2
discussion. Omit it entirely to accept the evaluator's own findings as
the golden answer, which is the common case. `--force` overwrites an
existing case_id; otherwise a repeat capture with the same id refuses
rather than silently clobbering a reviewed case.

A second path records golden cases from human review instead of raw
findings: `outer-loop findings review-run my-project 1 --criterion ac-1
--pass --verdict agree` (or `review-audit` for a north-star audit's
finding) stores a `FindingReview`, and `outer-loop golden
capture-from-review-run` / `capture-from-review-audit` turn the latest
review for a criterion into a golden case under `golden/` (or
`golden/northstar/` for audits). Reviews are additive annotations -- they
never change a run's outcome.

## Auditing the north star

Runs check one task spec; nothing checks the accumulated promoted project
against the vision. `outer-loop northstar audit-start my-project`
starts a project-scoped audit of master's HEAD against the structured
north star's acceptance criteria (requires the v3 structured shape --
`outer-loop northstar edit my-project --file north-star.json` migrates an
older plain-string north star; existing projects keep working on the old
shape until migrated). The audit pauses at `await_northstar_plan` (see
`outer_loop_northstar_evaluation_plan_harness_prompt.md` for the prompt
that step is driven by); submit with `outer-loop northstar
audit-submit-plan my-project <audit_id> --file plan.json`, check with
`outer-loop northstar audit-status my-project <audit_id>`. Failing
findings auto-log observations for later backlog drafting -- audits never
draft entries themselves. The audit evaluates a disposable detached
worktree, never the live workspace, and never merges anything back.

Repeat audits skip redundant work: every audit's final plan is saved as
`.outer_loop/northstar_plan_latest.json`, and the next audit reuses it
whole when the artifact hasn't changed (compared excluding
outer-loop bookkeeping commits), or carries forward entries the prior
plan marked `locked` -- only unlocked or new criteria pause for a fresh
plan. Set `"locked": true` on a plan entry whose mapping is stable
(typically `run-script` checks) to make future audits cheaper.

## Calibrating personas

Once real-world observations accumulate against a promoted run,
`outer-loop calibration run my-project 1 --persona-id <id>` compares
them to that run's own evaluation findings: an LLM analyst's semantic
`agreement_score` plus a mechanical Cohen's `kappa` over explicitly
paired verdicts (an observation only pairs when its `evidence` carries
both `acceptance_criterion_id` and a boolean `criterion_verdict` --
prose-only observations are skipped, never guessed at). Below
`--min-batch-size` (default 8) observations, status is
`insufficient_data` and no revision is proposed. A proposed revision
appends a new persona version -- existing personas are never edited.
Every cycle is committed to
`workspace/<project_id>/.outer_loop/calibration/<cycle_id>.json`;
`outer-loop calibration list my-project` shows them newest-first.

## Feeding production signal back in: observations

Once a run is promoted, real usage happens outside this system entirely
-- someone eventually notices something (it broke for a real user, it
quietly didn't do what the north star promised, or it landed well). Log
that as an `Observation` -- a plain fact, not a workflow step, so there's
no graph node or interrupt for it, just a git-backed record:

```bash
outer-loop observation log my-project \
  --summary "Checkout button unreachable via screen reader" \
  --run my-project/run-1 \
  --evidence '{"link": "https://example.com/ticket/42"}'

outer-loop observation list my-project
```

(`--evidence`/`--file` is freeform JSON -- links, quotes, metrics,
whatever's useful later; `--run` is optional.) Equivalently,
`backlog_graph.log_observation(base_dir, project_id, summary=..., run_id=None,
evidence=None)` / `backlog_graph.list_observations(base_dir, project_id)`
from Python. Stored at `workspace/<project_id>/.outer_loop/observations/
<observation_id>.json`, append-only, same as the persona pool and the
backlog -- nothing here is ever edited after logging.

Turning one or more observations into a new backlog entry still goes
through the *same* call as cold-start drafting --
`backlog_graph.supply_elicitation` / `outer-loop draft elicit` -- there is
no separate graph node or code path for this. What's different is only
the human-facing framing: a **third** Claude Desktop Project,
`outer_loop_observation_feedback_system_prompt.md`, kept separate from
both the north-star project and the cold-start elicitation project
because it's a different *kind* of reasoning -- diagnostic ("here's
evidence of what actually happened, what does that imply") rather than
speculative ("what should this project do next"). It insists every
acceptance criterion trace back to a specific observation, and it stops
and flags rather than drafting anything if an observation seems to
implicate the north star itself (north stars are never edited in this
system). Otherwise: `outer-loop draft start my-project` as usual, paste
in the relevant observations (from `observation list`) alongside the
north star/persona pool, and `outer-loop draft elicit` the result exactly
as in §3.3 of the E2E guide.

## Layout

```
outer_loop/
  state.py               -- OuterLoopState, BacklogDraftState, TaskSpec,
                             BacklogEntry, Observation, ArtifactSubmission,
                             ElicitationOutput, EvaluationFinding, Escalation,
                             EvaluationPlan, EvaluationPlanCriterion
  git_ops.py              -- deterministic: project/run init, .outer_loop/
                             protection, precondition check, promotion;
                             also the writer for project-level artifacts
  rubric_renderer.py       -- deterministic: acceptance_criteria -> promptfoo config
  evaluation_runner.py     -- shells out to `promptfoo eval`, parses the result
  plan_executor.py         -- resolves one criterion via a compiled evaluation
                             plan (run-script: deterministic subprocess;
                             read-code/read-output-file: one narrow, non-
                             agentic LLM call), or returns None to fall back
                             to a full agentic pass -- see "Evaluation plan
                             (opt-in)" above
  prompts.py               -- Spec-Delta Translator, Calibration Analyst,
                             PLAN_FILE_CHECK (plan_executor's narrow-file
                             check prompt)
  llm.py                   -- provider-agnostic get_llm()/call_json()/
                             call_json_validated()
  backlog_nodes.py          -- await_north_star, await_elicitation + routing
  backlog_graph.py          -- build_backlog_graph, start_backlog_draft,
                             supply_north_star, supply_elicitation,
                             list_backlog, log_observation, list_observations
  review.py                -- record_review, list_reviews,
                             reviews_for_criterion (additive human verdicts
                             on findings; see "Capturing golden cases")
  golden.py                -- capture_golden_case, capture_from_run --
                             `outer-loop golden capture`; see its docstring
                             for the escalation-eligibility decision
  northstar_graph.py       -- project-scoped north-star audit graph
                             (await_northstar_plan -> evaluate_northstar);
                             see "Auditing the north star" above
  nodes.py                 -- the per-run graph's nodes + routers
                             (prepare_run, await_inner_loop,
                             await_evaluation_plan [opt-in], evaluate [a
                             router once a plan exists], ...)
  graph.py                 -- build_graph, init_project, start_run, resume_run,
                             resume_evaluation_plan, pending_interrupt
  status.py                -- get_status()/describe_status() (per-run),
                             get_backlog_status()/describe_backlog_status()
                             (backlog-drafting), get_northstar_audit_status()/
                             describe_northstar_audit_status() (audits),
                             get_backlog_kanban()/describe_backlog_kanban()
                             (backlog entries bucketed into
                             todo/in_progress/done/failed, derived fresh from
                             each run's own run_meta.json + checkpoint state,
                             never a stored field), and
                             get_project_score()/describe_project_score()
                             (the latest finished audit's pass rate side by
                             side with every calibration cycle on file --
                             deliberately not fused into one number, since
                             an audit is project/master-scoped and a
                             calibration cycle is run+persona-scoped; see
                             its own docstring): read-only introspection
  cli.py                   -- the `outer-loop` command (Typer) -- thin
                             wrapper over everything above, see "Command
                             line" above
  calibration_graph.py      -- background ratchet (agreement_score from an
                             LLM analyst, plus kappa.cohens_kappa() as a
                             mechanical companion statistic), can flag
                             triggers_new_run
  kappa.py                  -- cohens_kappa(): small, dependency-free,
                             two-rater chance-corrected agreement statistic;
                             used by calibration_graph.py and
                             scenarios/_golden.py's score_golden_cases
  calibration.py            -- run_cycle_for_run/list_cycles: the real,
                             callable entrypoint for calibration_graph.py --
                             finds a run's real_observations/
                             evaluation_findings on disk, calls the cycle,
                             writes a git-backed calibration/ record, and
                             (if a revision is proposed) appends a new
                             persona version -- `outer-loop calibration run`
  sandbox.py                -- OS-level confinement (systemd-run --scope) for
                             every make/promptfoo subprocess call this
                             package makes on a worktree's behalf -- three
                             profiles (WORKTREE_WRITE, ARTIFACT_RUNTIME,
                             GRADER_READONLY); silently falls back to an
                             unsandboxed call wherever systemd-run isn't
                             usable (see `sandbox_status`)
  gitea.py                  -- opt-in, push-based mirroring of a project's
                             workspace to a Gitea instance (never gates or
                             rolls back the local commit on a push failure);
                             see outer_loop_gitea_onboarding.md for setup
  harness_supervisor.py     -- closes the "copy the harness's JSON into the
                             UI by hand" gap: spawns the right opencode
                             agent (see opencode/) against the right
                             worktree/sandbox profile, and calls the
                             matching resume function with its report
  opencode/                 -- three purpose-built, headless-safe (no "ask"
                             anywhere) opencode agent configs + adapted
                             harness prompts for automated inner-loop work
                             and evaluation-plan compilation; see its own
                             README.md for why three agents, not four
  scenarios/                -- thirteen runnable E2E demos, see scenarios/README.md
                             (scenarios 1 & 2 don't enable the evaluation-plan
                             stage; scenario 3 needs no graph/LLM/credential
                             at all; scenarios 4-13 cover sandboxing, the
                             harness supervisor, Gitea push, calibration +
                             kappa, the backlog kanban aggregator, the
                             project-score aggregator, drive-run-to-outcome,
                             review calibration, list-audits, and operator
                             score -- none of them need a
                             real LLM/opencode/Gitea/systemd either, via fake
                             stand-ins on PATH or the cheapest-real-path
                             escalation trick, e.g.)
```

(`pyproject.toml`, alongside this directory, is what turns `pip install
-e .` into the `outer-loop` command.)

## Minimal usage

```python
from pathlib import Path
from outer_loop import backlog_graph
from outer_loop import graph as outer_loop

base_dir = Path("./outer-loop-home")   # contains workspace/ and worktrees/

outer_loop.init_project(base_dir, "my-project")  # once; fails if it exists

# --- backlog drafting: no worktree yet ---------------------------------
bg = backlog_graph.build_backlog_graph(backlog_graph.build_backlog_checkpointer("backlog.db"))
result, bconfig = backlog_graph.start_backlog_draft(bg, project_id="my-project", base_dir=base_dir)
assert backlog_graph.is_paused(result)
print(backlog_graph.pending_request(result)["instructions"])
# paused at await_north_star (a project's first-ever draft) or straight
# at await_elicitation (north star already exists) -- pending_request()
# tells you which by its shape.

# ... draft the north star however you like (a chat conversation is the
#     expected way) ...
result = backlog_graph.supply_north_star(bg, bconfig, north_star="...")
assert backlog_graph.is_paused(result)  # now at await_elicitation

# ... review the persona pool the interrupt payload handed you, draft any
#     new personas + a task spec ...
result = backlog_graph.supply_elicitation(
    bg, bconfig,
    new_personas=[{"id": "persona-x", "name": "...", "role": "...", "disposition": "..."}],
    task_spec_draft={
        "objective_summary": "...",
        "acceptance_criteria": [
            {"id": "ac-1", "persona_id": "persona-x", "statement": "...", "classification": "structural"},
        ],
        "confidence": "low",
    },
)
assert not backlog_graph.is_paused(result)  # session finished
task_spec_id = result["backlog_entry"]["task_spec_id"]

# --- starting a run from that backlog entry -----------------------------
checkpointer = outer_loop.build_checkpointer("checkpoints.db")
g = outer_loop.build_graph(checkpointer)

result, config = outer_loop.start_run(
    g, project_id="my-project", run_number=1, base_dir=base_dir, task_spec_id=task_spec_id,
)
assert outer_loop.is_paused(result)  # prepare_run already ran; paused at await_inner_loop
worktree = outer_loop.pending_task_spec(result)  # -> the task_spec the harness should work

# ... any harness works the worktree at base_dir/worktrees/my-project/run-1,
#     commits a Makefile (run/test targets) + AGENTS.md + the artifact ...

result = outer_loop.resume_run(g, config, {
    "harness_used": "claude-code",
    "commit_sha": "<HEAD of the worktree after the harness's commit>",
    "inner_loop_gate_status": "passed",
    "submitted_at": "2026-09-17T09:00:00Z",
})
# result["outcome"] is "promoted" once every acceptance criterion passes,
# or the graph pauses again for another retry, same worktree/branch --
# that retry loop (translate_spec_delta) is still fully automated.
```

## Running on a different machine than where you draft north star/elicitation

Nothing in this package assumes co-location. `outer_loop` is a plain
Python package plus git worktrees plus SQLite checkpointer files --
run it (and your coding-agent CLI harness, if that's also remote) on
whichever machine, and use `outer_loop.get_status(...)` /
`outer_loop.get_backlog_status(...)` / `pending_task_spec(...)` /
`backlog_graph.pending_request(...)` from there to know what's needed
next. The manual calls (`backlog_graph.supply_north_star(...)`,
`backlog_graph.supply_elicitation(...)`, `resume_run(...)`) just need a
Python dict -- however you draft that content (a chat conversation on a
different machine, an editor, anything), you move the resulting JSON
across yourself and pass it to the call on the machine running the
relevant graph. There is no requirement that the process holding the LLM
credentials for `translate_spec_delta`/`evaluate` is the same one you're
chatting with.

## Scenarios

`scenarios/` has two full, runnable end-to-end demos (a static README and
a real CLI tool) exercising this exact code path, each under 10 minutes --
plus `scenario_3_golden_calibration.py`, that needs no graph run at all: a
minimal, synthetic-data scaffold proving the shape of a golden-run
calibration check (capture a golden answer, re-score a candidate evaluator
against it in shadow mode, diff the two) ahead of the fuller, still-
`PROPOSED` golden-set calibration design in the blueprint's §7.2/§7.3.

Five more (4-8) cover everything added since: sandbox plumbing's fallback
behavior on a systemd-less container (`scenario_4_sandbox.py`);
`harness_supervisor.py`'s resume-automation, against a fake `opencode`
stand-in that really commits into a real worktree
(`scenario_5_harness_supervisor.py`); `gitea.py`'s push integration,
against a fake Gitea REST server (`scenario_6_gitea.py`);
`calibration.py`/`kappa.py`'s plumbing and edge cases, including the
LLM-free `insufficient_data` path exercised for real
(`scenario_7_calibration.py`); and `status.get_backlog_kanban()`, against
four backlog entries driven to all four real lifecycle states -- including
the cheapest-real-path trick for an escalation (a rogue commit under
`.outer_loop/`, which `check_precondition` catches before any LLM call is
ever needed) (`scenario_8_backlog_kanban.py`). None of these five need a
real LLM/opencode/Gitea/systemd credential or install. `python -m
outer_loop.scenarios.run_all` runs all thirteen. See `scenarios/README.md`.


## Claude Desktop on a human device → Ubuntu AI host

For LAN SSH-based host provisioning from Claude Desktop, follow [`CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md`](CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md). It uses a local stdio MCP process on the human device and a restricted forced-command SSH account on Ubuntu. It does not expose arbitrary shell access.

For goal/specification convergence and the initial heterogeneous domain catalogue, see [`GOAL_CONVERGENCE_DESIGN.md`](GOAL_CONVERGENCE_DESIGN.md).


## Open Science Desktop (data science / analysis)

For the specific [ai4s-research/open-science](https://github.com/ai4s-research/open-science) workbench, see [OPEN_SCIENCE_DESKTOP_INTEGRATION.md](OPEN_SCIENCE_DESKTOP_INTEGRATION.md). This is not OSF / Open Science Framework.

## Factory Intelligence and self-improvement (v20.4)

FIES adds durable event capture, immutable dataset snapshots, independent expert assessments, descriptive agreement reports, and controlled experiment records. See:

- `FACTORY_INTELLIGENCE_AND_EVALUATION.md` — dataset lifecycle, evaluation and agreement architecture.
- `DOGFOODING_SELF_IMPROVEMENT.md` — safe self-use, candidate improvement, release governance and first internal dogfooding mission.

Start with `outer-loop fies status`. The subsystem captures selected CLI lifecycle events on a best-effort basis. It does not autonomously modify, merge, or deploy production code.
