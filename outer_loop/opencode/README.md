# Unattended opencode agents for outer_loop

Three purpose-built opencode agents, for the two outer_loop stages that
can actually run unattended today, plus the harness prompts they're
built from. Not a replacement for your own interactive opencode setup
(omo + mattpocock, or whatever you drive sessions with by hand) --
these only ever get selected explicitly, by name, from a script:

```
opencode run --agent inner-loop-auto            --dir <worktree_path> --format json "<task>"
opencode run --agent eval-plan-auto-run          --dir <worktree_path> --format json "<task>"
opencode run --agent eval-plan-auto-northstar    --dir <audit_worktree_path> --format json "<task>"
```

Your interactive default agent is never touched by this -- `--agent`
picks one of the three below by name every time, so there's no risk of
silently falling back to your fat/interactive config in an unattended
run.

## Why three, not four

Four stages were discussed as automatable: the inner loop, the two
evaluation-plan variants (run and north-star audit), and evaluation
itself. Only the first three are actually reachable through an
opencode agent you select. Evaluation (`evaluate()` /
`evaluate_northstar()` in `nodes.py`) already runs its own coding-agent
SDK today, via `promptfoo`, on a different provider entirely
(`openai:codex-sdk`, set in `rubric_renderer.py`) -- not opencode.
That call has been fully unattended for as long as it's existed
(`sandbox_mode: "danger-full-access"`, `approval_policy: "never"` --
see the comment beside those two lines in `rubric_renderer.py`), and is
now confined at the OS level regardless of provider by
`sandbox.GRADER_READONLY` (see `evaluation_runner.run_promptfoo_eval`
and `sandbox.py`'s own module docstring). Switching that provider to an
opencode-backed one, if `promptfoo` supports it, is a separate decision
from anything in this directory.

## How the permission config maps to what each stage needs

- **`inner-loop-auto`** (used only when a run's `auto` flag is `True`;
  `auto=False` never touches this file at all, per your own call on
  that): full `edit` access, except `.outer_loop/**`, denied outright
  -- nothing under there is ever the harness's to write, and
  `check_precondition` (see `nodes.py`) already independently detects
  and escalates on any change there regardless, so this permission is
  belt-and-suspenders, not the only guard.
- **`eval-plan-auto-run`** / **`eval-plan-auto-northstar`**: `edit:
  "deny"` outright -- compiling a plan never needs to write anything;
  `await_evaluation_plan`/`await_northstar_plan` commit the plan
  themselves once a human (or the supervisor, see
  `harness_supervisor.py`) resumes with it. `bash` is a narrow allow-
  list for investigation only (`ls`, `cat`, `grep`, `find`, and the
  Makefile's own `ready`/`run`/`stop`/`test` targets to observe
  behavior) -- everything else denied.

No agent here uses `"ask"` anywhere in its `permission` object. These
only ever run headlessly; `"ask"` prompts a person, and there's no one
there to answer it -- it would just hang. Each prompt in `prompts/`
tells the agent to treat a denied action as "stop and report blocked",
not as something to route around.

## What this doesn't do on its own

Filesystem permissions here stop a well-behaved agent's own structured
edit tool from touching the wrong path. They do **not** stop a
permitted `bash` command from writing somewhere else via shell
redirection -- see `sandbox.py`'s module docstring for that gap and
what closes it. Whatever actually invokes `opencode run --agent ...`
(you, today; `harness_supervisor.py`, once that's wired up) is
responsible for wrapping the launch in `sandbox.sandboxed_run(...,
profile=sandbox.WORKTREE_WRITE)` for `inner-loop-auto`, or
`sandbox.GRADER_READONLY` for the two eval-plan agents -- this
directory only configures the agent, it doesn't sandbox the process
that runs it.
