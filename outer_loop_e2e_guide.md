# Outer Loop — end-to-end guide (CLI)

A step-by-step runbook for taking a project from zero to a promoted run,
using the `outer-loop` command (see `cli.py`). No Python script needed
for day-to-day use — a Python API still exists underneath for scripting
or a custom `evaluation_runner`, but every step below is a shell command.

---

## 0. Install & prerequisites

```bash
pip install -e .          # from the directory containing pyproject.toml
export ANTHROPIC_API_KEY=sk-...   # or OUTER_LOOP_PROVIDER/OUTER_LOOP_MODEL + that provider's key
npm install -g promptfoo  # optional -- only needed for real (non-scenario) evaluation
```

Pick a `base_dir` — one directory that will hold every project's
`workspace/` and `worktrees/`, plus the two SQLite checkpointer files.
Set it once so you don't need `--base-dir` on every command:

```bash
export OUTER_LOOP_BASE_DIR=./outer-loop-home
```

(Every command below also accepts `--base-dir PATH` to override this
per-call.)

## 1. One-time setup: the Claude Desktop Projects

Create one Claude Project (claude.ai or the desktop app) per role below
and paste that file's contents into its custom instructions. Files live
in `outer_loop/`:

| Project name (yours to choose) | System prompt file | Used for |
|---|---|---|
| e.g. "Outer Loop — North Star" | `outer_loop_desktop_north_star_project_prompt.md` | Structured north-star creation/editing, audit planning |
| e.g. "Outer Loop — Elicitation" (cold start) | `outer_loop_desktop_initial_elicitation_project_prompt.md` | First backlog entry after the north star exists |
| e.g. "Outer Loop — Elicitation" (backlog) | `outer_loop_desktop_backlog_elicitation_project_prompt.md` | Later entries from existing context |
| e.g. "Outer Loop — Observation Feedback" | `outer_loop_desktop_review_observations_project_prompt.md` | Audit-finding review, observations, references, optional drafting |

Set all four up once, reuse them for every project. The older generic
filenames (`outer_loop_north_star_system_prompt.md` et al, if you still
see them referenced) are superseded by the four files above.

You'll go back to the North Star and Elicitation projects every time you draft a backlog entry from
scratch; the Observation Feedback project is for later, once a run has been promoted and you
have real usage to feed back in (§11).

## 2. Initialize a project (once per project)

```bash
outer-loop init my-project
```

Fails with a clear error if `my-project` already exists under `base_dir`.

## 3. Draft a backlog entry

This is the part that happens partly in chat.

### 3.1 Start a drafting session

```bash
outer-loop draft start my-project
```

Prints a JSON block with a `draft_id` — **save it**, every other `draft`
command needs it, and (unlike `project_id`/`run_number`) it can't be
reconstructed later if you lose it before the session finishes. It also
prints `pending`, which tells you where you landed:

- only `project_id` + `instructions` → you're at **await_north_star**
  (this project has no north star yet) — go to 3.2.
- also has `north_star` + `persona_pool` → you're at **await_elicitation**
  (north star already exists, skipped straight past it) — skip to 3.3.

### 3.2 Draft the north star (only if you landed at `await_north_star`)

1. Open your **North Star** Claude Project chat, tell it which project
   this is for. It interviews you toward a concrete vision statement and
   ends with a JSON block: `{"north_star": "..."}`.
2. Bring that back to the CLI — paste the chat's JSON block verbatim
   (`--text` accepts either the raw string or that block):

```bash
outer-loop draft north-star <draft_id> --text '{"north_star": "..."}'
```

   A malformed or blank north star fails with a clear error and writes
   nothing. This prints `pending` again — now the `await_elicitation`
   shape, with `north_star` and `persona_pool` (`[]` on a brand-new
   project) included, ready to paste into the next chat.

### 3.3 Draft personas + the task spec (`await_elicitation`)

1. Open your **Elicitation** Claude Project chat. Paste in the project's
   north star and current persona pool (from the `pending` you just
   printed, or from `outer-loop draft status <draft_id>` if you're
   coming back to this later).
2. Work through it in chat — reuse existing personas where they fit, add
   new ones only if genuinely needed, then draft the task spec. It ends
   with a JSON block:
   ```json
   {
     "new_personas": [...],
     "task_spec_draft": {
       "objective_summary": "...",
       "acceptance_criteria": [...],
       "confidence": "low"
     }
   }
   ```
3. Save that block to a file and supply it:

```bash
outer-loop draft elicit <draft_id> --file elicitation.json
# or, inline: outer-loop draft elicit <draft_id> --payload '{...}'
# or, piped:  cat elicitation.json | outer-loop draft elicit <draft_id>
```

Fails with a clear error (nothing written) if a persona doesn't match
the expected shape, the task-spec draft doesn't validate, or it has **no
`"structural"` acceptance criterion** — fix it in chat and re-run rather
than working around the rejection. On success this prints the finished
`backlog_entry`, including its `task_spec_id` — that's what `run start`
needs next.

### 3.4 (Optional) draft more backlog entries

Repeat step 3 as many times as you like — `draft start` for the same
project skips `await_north_star` automatically once §3.2 has happened
once. Concurrent drafting sessions for the same project are fine; no
locking at this stage.

### 3.5 See what's in the backlog

```bash
outer-loop backlog list my-project
```

## 4. Start a run from a backlog entry

Pick a `task_spec_id` from §3.5 (or the one you just drafted):

```bash
outer-loop run start my-project <task_spec_id>
```

Cuts the worktree, runs the deterministic `prepare_run` step, and prints
`worktree_path`, `run_branch`, and the `task_spec` to hand your harness.
`run_number` defaults to one past the highest existing `run-N` for this
project — pass `--run-number N` to pick one explicitly. Fails with a
clear error if `task_spec_id` doesn't match any backlog entry — check
with `backlog list` above.

## 5. Run your coding-agent harness against the worktree

`worktree_path` is a real git worktree, checked out on its own branch.
Point your harness (Claude Code, or whatever CLI you're using) at that
directory with the printed `task_spec`'s `objective_summary`/
`acceptance_criteria` as its brief. Two things are mandatory before you
can resume:

- A `Makefile` with `install`, `run`, `test`, `ready`, and `stop` targets
  (`ready`/`stop` may be `@true` no-ops if the artifact has nothing live
  to bring up -- but the targets must exist).
- An `AGENTS.md` explaining how to run/inspect the artifact.

The harness should commit its own work normally (`git add` / `git
commit`, from inside `worktree_path`) — just don't touch `.outer_loop/`
in there; it's owned by the outer loop and chmod'd read-only whenever it
isn't actively writing, and tampering with it gets caught on resume
regardless.

```bash
cd <worktree_path>
# ... your harness does its work, commits ...
```

## 6. Submit the harness's work

```bash
outer-loop run resume my-project 1 --harness-used claude-code --gate passed
```

`--commit-sha` defaults to HEAD of the run's worktree if you don't pass
it; `submitted_at` is always filled in automatically. `--gate` must be
`passed` or `failed` (this is your harness's own test gate, not the
outer loop's evaluation). For scripted use, `--payload '{...}'` (or
`--file`) takes the full submission JSON instead of the flags above.

A malformed submission fails with a clear error — the run stays cleanly
paused at `await_inner_loop`, nothing is lost.

## 7. What happens next

`run resume` triggers the deterministic precondition check, then
evaluation, and prints one of three shapes:

- **`{"phase": "finished", "outcome": "promoted"}`** — the run branch has
  been merged into `master` in `workspace/my-project/`. Done.
- **`{"phase": "retry", "task_spec": {...}}`** — a structural
  precondition failure or a failed evaluation criterion triggered
  `translate_spec_delta` (a real, automatic LLM call — no human
  involved), which produced a new `task_spec` version and looped back to
  `await_inner_loop`. Go back to step 5 with the *same* worktree and the
  new `task_spec`, then step 6 again.
- **`{"phase": "escalated", "escalation": {...}}`** — something needs a
  human; `escalation.trigger_reason` says why. Escalation isn't
  something you retry in-place. Decide what changed (a sharper
  acceptance criterion, a different persona, a structural precondition
  your harness needs to fix) and draft a **new** backlog entry (§3)
  reflecting it, then start a new run (§4) — this system never edits an
  existing task spec or backlog entry to work around a failure.

## 7b. Evaluation plan (every run unless opted out)

Unless §4 used `--disable-evaluation-plan`,
a passing precondition pauses at `await_evaluation_plan` instead of going
straight to evaluation. Investigate the real artifact once (read `AGENTS.md`
and `.outer_loop/task_spec.json` in the worktree -- see
`outer_loop/outer_loop_evaluation_plan_harness_prompt.md` for the prompt this
step is designed to be driven by) and map each acceptance criterion to the
cheapest sufficient check (`run-script` / `read-code` / `read-output-file` /
`use-live-artifact`), then submit:

```bash
outer-loop run submit-evaluation-plan my-project 1 --file plan.json
# plan.json: {"source_commit": "...", "criteria": [{check_id, location, method, verification_notes, script?}]}
# --payload '{...}' or stdin pipe work too; source_commit defaults to worktree HEAD
```

`evaluate` then resolves plan-covered criteria cheaply (`plan_executor` --
no spawned harness for those) and promptfoos only the remainder. Anything
the plan can't resolve falls back to a full pass rather than guessing.
With `--disable-evaluation-plan`, everything in §7 applies unchanged.

## 8. Checking status at any time (including from a different machine)

```bash
outer-loop run status my-project 1
outer-loop draft status <draft_id>
```

Both work from a fresh shell, days later, on any machine that can see
`base_dir` — they only read the checkpointer db and the git history, not
anything held in memory from earlier commands.

## 9. Sanity-checking your install with the bundled scenarios

Two small, fully scripted end-to-end demos exercise this exact code path
(including a real spec-delta LLM call) without needing `promptfoo` or a
real harness. These still run as Python, not through the CLI — they're
a self-contained regression check, not a usage pattern:

```bash
python -m outer_loop.scenarios.scenario_1_readme_quickstart
python -m outer_loop.scenarios.scenario_2_imgshrink_cli
# or both, with a summary:
python -m outer_loop.scenarios.run_all
```

## 10. Running the two chats on a different machine than the CLI

Nothing here assumes co-location. Draft in the two Claude Projects from
wherever's convenient; run `outer-loop` (and your harness, if that's
also remote) on whichever machine holds the LLM credentials for
`translate_spec_delta`/`evaluate` and has `base_dir` mounted. The only
things that cross machines are plain JSON (what you paste from chat into
`draft north-star`/`draft elicit`) — move it however you like (a file,
a paste, anything); the CLI itself never needs network access to the
machine you're chatting from.

## 11. Feeding real usage back in, after a promotion

Once §7 ends with `{"phase": "finished", "outcome": "promoted"}`, whatever
happens next happens out in the real world, outside this system. When
someone notices something about it — it broke for a real user, it
quietly missed what the north star promised, or it landed well — log it
as an observation. No draft session needed for this part, just a plain
fact:

```bash
outer-loop observation log my-project \
  --summary "Checkout button unreachable via screen reader" \
  --run my-project/run-1 \
  --evidence '{"link": "https://example.com/ticket/42"}'
```

`--run` and `--evidence`/`--file` are both optional; `--summary` is the
only required part. Check what's on file for a project any time with:

```bash
outer-loop observation list my-project
```

When you have enough observations to act on, draft a new backlog entry
from them the same way as §3, with one difference — use the third chat
(your **Observation Feedback** project, §1) instead of Elicitation for
step 3.3, and paste in the relevant observations (from `observation
list`) alongside the north star and persona pool. It still ends with the
same `{"new_personas": [...], "task_spec_draft": {...}}` JSON block, fed
to the exact same command:

```bash
outer-loop draft elicit <draft_id> --file feedback.json
```

Everything from §3.5 onward (`backlog list`, `run start`, ...) is
unchanged — an observation-driven backlog entry is not a different kind
of backlog entry, just one that traces back to logged evidence instead of
a cold-start conversation. Malformed observation evidence, or the
project-doesn't-exist case, fail exactly like the other `draft
`/`backlog` commands — see the error table below.

---

## Quick reference

| Step | Command |
|---|---|
| Init a project | `outer-loop init PROJECT_ID` |
| Start drafting | `outer-loop draft start PROJECT_ID` |
| Supply the north star | `outer-loop draft north-star DRAFT_ID --text '{...}'` |
| Supply personas + task spec | `outer-loop draft elicit DRAFT_ID --file elicitation.json` |
| Check a drafting session | `outer-loop draft status DRAFT_ID` |
| List the backlog | `outer-loop backlog list PROJECT_ID` |
| Log an observation | `outer-loop observation log PROJECT_ID --summary '...' [--run ...] [--evidence '{...}']` |
| List observations | `outer-loop observation list PROJECT_ID` |
| Start a run | `outer-loop run start PROJECT_ID TASK_SPEC_ID` |
| Start a run (no eval plan) | `outer-loop run start PROJECT_ID TASK_SPEC_ID --disable-evaluation-plan` |
| Submit an evaluation plan | `outer-loop run submit-evaluation-plan PROJECT_ID RUN_NUMBER --file plan.json` |
| Submit the harness's work | `outer-loop run resume PROJECT_ID RUN_NUMBER --harness-used ... --gate passed\|failed` |
| Check a run | `outer-loop run status PROJECT_ID RUN_NUMBER` |
| Capture a golden case | `outer-loop golden capture PROJECT_ID RUN_NUMBER [--correction ...] [--force]` |
| Edit north star (structured) | `outer-loop northstar edit PROJECT_ID --file north-star.json` |
| Start a north-star audit | `outer-loop northstar audit-start PROJECT_ID` |
| Submit an audit plan | `outer-loop northstar audit-submit-plan PROJECT_ID AUDIT_ID --file plan.json` |
| Review a finding | `outer-loop findings review-run PROJECT_ID RUN_NUMBER --criterion AC-ID --pass/--fail --verdict agree/disagree` |
| Run a calibration cycle | `outer-loop calibration run PROJECT_ID RUN_NUMBER --persona-id PERSONA_ID [--min-batch-size N]` |
| List calibration cycles | `outer-loop calibration list PROJECT_ID` |

| Error | What it means |
|---|---|
| `error: 'PROJECT_ID' already exists...` | `init` called twice for the same project |
| `error: no backlog entry '...' for project...` | `task_spec_id` doesn't match any backlog entry — check `backlog list` |
| `error: no such project: ...` | `observation log`/`list` (or a `draft`/`run` command) referenced a `PROJECT_ID` that hasn't been `init`'d |
| `error: summary must be a non-empty string` | `observation log` needs a real `--summary`, not blank |
| `error: ... does not match ...` | The pasted JSON doesn't match the expected shape, or (elicitation only) has no `"structural"` criterion — fix in chat, re-run |
| `error: ... promptfoo ...` | The `promptfoo` CLI isn't installed/on `PATH` — `npm install -g promptfoo` |
| escalation with `trigger_reason: "outer_loop_directory_tamper"` | Something wrote into `.outer_loop/` inside the run's worktree outside the outer loop's own writes — check what the harness touched |

## Python API (still available)

Everything above is a thin wrapper — `import outer_loop` gives you the
same calls programmatically (`outer_loop.init_project`,
`outer_loop.backlog_graph.start_backlog_draft`, `outer_loop.start_run`,
`outer_loop.resume_run`, `outer_loop.get_status`,
`outer_loop.backlog_graph.log_observation`,
`outer_loop.backlog_graph.list_observations`, ...), needed for: a
custom `evaluation_runner` (the CLI always uses the real `promptfoo`
one), embedding this in another tool, or the bundled scenarios. See the
README's "Minimal usage" section for the equivalent Python, and note the
one import-order pitfall it calls out: use a single top-level `import
outer_loop` rather than aliasing a submodule as `outer_loop`, or the
`status`/`backlog_graph` helpers silently go missing.
