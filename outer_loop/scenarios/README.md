# Scenarios

Thirteen small, fast, self-contained end-to-end runs. Scenarios 1 & 2 run
against the real git/worktree architecture in the v2 Blueprint -- every
step is real (temp directory, `git init`, `git worktree add`, real
commits, two real SQLite checkpointers -- one per graph, see below -- a
real LangGraph interrupt/resume cycle, a real `git merge` on promotion,
and now a real golden-case capture + shadow-run check after promotion,
see below) except the grading step, which is faked -- see below for why.
Scenario 3 is different in kind: no git, no LangGraph, no LLM call --
purely synthetic data exercising the golden-run scorer's math directly.

Scenarios 1 & 2 follow the same shape (see `_harness.py`): project init
-> backlog draft (`backlog_graph.py`'s own graph: pause at
`await_north_star` -> supply a fixed `NORTH_STAR` -> pause at
`await_elicitation` -> supply fixed `PERSONAS`/`ELICITATION_OUTPUT`,
standing in for a human's two chat sessions -> one backlog entry
produced) -> `start_run` selects that backlog entry, cuts the worktree,
and the per-run graph's deterministic `prepare_run` step turns it into
task_spec v1 -> pause at `await_inner_loop` -> fake harness commits a
deliberately broken v1 -> fake evaluator fails it -> real spec-delta LLM
call -> pause again, same run -> restart-persistence check (checkpointer/
graph objects torn down and rebuilt from disk) -> fake harness commits a
fixed v2 -> fake evaluator passes it -> `git merge` promotes -> a
GoldenCase is captured from this run's own final task_spec + findings and
immediately re-scored in shadow mode against the same commit, asserting
full self-agreement (see "Golden-run calibration scaffold" below). Only
the domain files differ between scenarios 1 & 2, which is the point: the
outer loop's own code never branches on what kind of thing it's
evaluating.

| Scenario | Domain | What's different |
|---|---|---|
| `scenario_1_readme_quickstart.py` | A static README | `make run` just cats a file; evaluation reads text |
| `scenario_2_imgshrink_cli.py` | A real CLI (`imgshrink.py`) | `make run`/direct invocation actually executes a program; evaluation runs it with a bad input and inspects real output |
| `scenario_3_golden_calibration.py` | Synthetic (no domain) | No graph run at all -- hand-crafted golden cases that deliberately disagree with a canned evaluator, to exercise the scorer itself rather than the capture plumbing |

Ten more, `scenario_4` through `scenario_13`, cover everything added
after the v2 Blueprint's original three -- OS-level sandboxing, the
opencode-based resume-automation supervisor, Gitea push mirroring,
calibration + Cohen's kappa, the backlog kanban aggregator, the
project-score aggregator, drive-run-to-outcome, review calibration,
list-audits, and operator score. Each follows the same "real code, faked
only where a real credential/install/systemd would otherwise be required"
discipline as scenarios 1 & 2 -- see each scenario file's own module
docstring for exactly what's real and what's faked, and why (the pattern
below just summarizes scenarios 4-9):

| Scenario | What's exercised | What's faked, and why |
|---|---|---|
| `scenario_4_sandbox.py` | `sandbox.py`'s profile validation, `.gitignore` parsing, and the real fallback path when `systemd-run` isn't usable | Nothing faked -- this container genuinely has no systemd, so it's exercising the real fallback, not standing in for one |
| `scenario_5_harness_supervisor.py` | `harness_supervisor.py` end to end: `_extract_final_json` parsing, `run_inner_loop_auto` against a real worktree (real commit, real `resume_run`, real `check_precondition`/`evaluate`/`promote`), the "blocked" path, the precondition guard | A fake `opencode` stand-in script on `PATH` (no real opencode install/credentials in this environment) and a fake `promptfoo` (same reason scenarios 1 & 2 fake evaluation) |
| `scenario_6_gitea.py` | `gitea.py`'s REST calls (`_owner`, `ensure_repo`'s idempotent 409 handling, `ensure_remote`) against a real HTTP server, and `push()`'s own real failure-handling contract, plus `git_ops.py`'s two wired-in push call sites | A minimal fake Gitea server implementing just the REST API, not git's smart-HTTP protocol -- `push()`'s real, honest failure against it is exactly what's being tested |
| `scenario_7_calibration.py` | `kappa.cohens_kappa()`'s edge cases, `calibration_graph._paired_kappa_labels()`'s fail-closed evidence convention, and `calibration.run_cycle_for_run()`'s `insufficient_data` path end to end (real project/run/persona/observations, real git commit of the calibration record) | Only the "completed, LLM proposes a revision" path, via a monkeypatched `run_calibration_cycle` -- the `insufficient_data` path already returns before any LLM call, so it needs no fake at all |
| `scenario_8_backlog_kanban.py` | `status.get_backlog_kanban()`/`describe_backlog_kanban()` against all four real lifecycle states (todo, in_progress, done, failed) | Only evaluation itself (same fake `promptfoo` as scenario 5) -- "failed" is reached via the cheapest real path, a rogue commit under `.outer_loop/` that `check_precondition`'s tamper check catches before any LLM call |
| `scenario_9_project_score.py` | `status.get_project_score()`/`describe_project_score()`: picking the *latest finished* audit by real commit time (not by `audit_id` string, which is random, not chronological -- deliberately committed out of alphabetical order to prove it), computing its pass rate from a real `findings.json`, and surfacing a real `calibration.run_cycle_for_run()` record alongside it, unfused | Nothing faked -- the calibration cycle takes the same `insufficient_data` real path scenario 7 does, so no LLM call is needed here either |

## Running them

```bash
python -m outer_loop.scenarios.scenario_1_readme_quickstart
python -m outer_loop.scenarios.scenario_2_imgshrink_cli
python -m outer_loop.scenarios.scenario_3_golden_calibration
python -m outer_loop.scenarios.scenario_4_sandbox
python -m outer_loop.scenarios.scenario_5_harness_supervisor
python -m outer_loop.scenarios.scenario_6_gitea
python -m outer_loop.scenarios.scenario_7_calibration
python -m outer_loop.scenarios.scenario_8_backlog_kanban
python -m outer_loop.scenarios.scenario_9_project_score
python -m outer_loop.scenarios.scenario_10_drive_run_to_outcome
python -m outer_loop.scenarios.scenario_11_review_calibration
python -m outer_loop.scenarios.scenario_12_list_audits
python -m outer_loop.scenarios.scenario_13_operator_score

# or all thirteen, with a summary
python -m outer_loop.scenarios.run_all
```

Scenarios 1 & 2 are each independently well under 10 minutes -- in
practice a couple of minutes of real LLM time total. Scenario 3 needs no
credential and makes no network call, so it runs in well under a second.
Scenarios 4-13 likewise need no real LLM/opencode/Gitea/systemd credential
or install, and each runs in well under a minute.

## Golden-run calibration scaffold

A minimal, deliberately small slice of `outer_loop_golden_set_design.md`'s
proposal (see the blueprint's §7.2/§7.3, both still `PROPOSED`) now has
real code -- `_golden.py` here (scoring only, see below), the real
`outer_loop/golden.py` + `outer-loop golden capture` CLI command (capture,
against a project's actual runs, not scenario data), plus the step
described above in scenarios 1 & 2 and all of scenario 3. It is still
**not** a full implementation of that design: no Langfuse, no
project/package two-tier storage, no draft -> review -> approve lifecycle,
and no `outer-loop golden run` (scoring a captured suite) -- there's
nothing real yet to point that at, since `golden capture` only just
started producing real cases. See `outer-loop-blueprint-v8.html` §6.3 and
`outer_loop/golden.py`'s docstring for the escalation-eligibility decision
that came with making capture real.

Scenarios 1 & 2's golden step only ever proves *wiring* -- it re-runs the
exact same deterministic fake judge against the exact same commit it just
graded, so it must agree with itself 100%; a mismatch there is a capture/
scoring bug, not a calibration finding. Scenario 3 is where real
disagreement gets exercised: it hand-builds cases where the golden answer
and a canned candidate evaluator deliberately differ -- both directions
from the blueprint's §7.2 discussion (a false negative, where the
evaluator wrongly fails something a human says is fine, and a false
positive, where it wrongly passes something a human found a real gap
in) -- and asserts the scorer's aggregate agreement rate and per-criterion
diff match a hand-computed expectation.

## What's real and what's faked, and why

**North star + elicitation are faked, on purpose -- they're meant to be
manual.** Each scenario's `NORTH_STAR`/`PERSONAS`/`ELICITATION_OUTPUT`
constants are exactly what a human would have typed across two separate
backlog-drafting chats, handed to `backlog_graph.supply_north_star(...)`
and `backlog_graph.supply_elicitation(...)`. There's no LLM call to fake
here; this *is* the real, intended shape of those steps in this package
now, not a stand-in for something more automated.

**Spec-delta translation calls the real `get_llm()`** from `llm.py` --
it's the one step deliberately left automated (same-run retries need to
be fast, not wait on a human). Both scenarios' v1 is deliberately
broken, so this always fires; running a scenario needs a real
`ANTHROPIC_API_KEY` (or whatever `OUTER_LOOP_PROVIDER`/`OUTER_LOOP_MODEL`
point at; see `../llm.py`). If that key isn't set, a scenario prints why
and skips itself rather than failing the suite.

**Evaluation is faked.** The real mechanism -- `promptfoo`'s
`agent-rubric` assertion spawning a sandboxed coding-agent SDK -- needs
`promptfoo` installed (`npm install -g promptfoo`) and credentials for
whichever grading-agent SDK it's configured to use, on top of the outer
loop's own LLM credentials. Rather than require both to run a 10-minute
demo, each scenario supplies a `fake_evaluation_runner` (see the
`_judge()` function in each scenario file) that does something honest
in place of a real coding-agent investigation: it actually runs `make
run` (or, for the CLI, invokes the program directly with a bad input,
exactly as that scenario's `AGENTS.md` instructs) and inspects the real
output with plain string logic. It's reading real, harness-committed
files and real subprocess output -- not a canned response -- which is
enough to exercise the whole graph (precondition check, gate, spec-delta,
promotion) honestly.

To run against the real evaluation engine instead, install `promptfoo`
and pass `evaluation_runner=outer_loop.evaluation_runner.run_promptfoo_eval`
(the default if you omit the override entirely) to `graph.start_run(...)`.
