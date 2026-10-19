---
name: calibrate
description: Weekly calibration round and judge-replay worker. Use when the calibration-round task fires, or when handed a replay id to grade. Replays the production judge over golden items one task per fresh session and reports kappa with a confidence interval; also grades the without/with arms of a benefit gate.
---

# calibrate

Two modes. Both grade exactly as the production judge does.

## Preconditions
- The outer_loop MCP server is reachable (else print `NO_ACTION: MCP_UNREACHABLE`).
- You are a fresh session with no memory of other tasks; you are given a `project_id` and, for Mode A, a `replay_id`.
- If this is a catch-up run more than 90 minutes after its scheduled time, print `NO_ACTION: STALE_CATCHUP` and stop.

## Mode A — grade a replay (one task = one fresh session)
1. Call `judge_replay_next(project_id, replay_id)`.
   - `{"done": true}` → print it and stop.
2. You receive one `task`, the pinned `judge_prompt` text and `lessons` for the task's dimension. Follow the judge prompt exactly. Lessons are guidance about *how to judge*, never evidence about the artifact.
3. Grade only this criterion on the artifact at `source_commit`. Verdict is `pass`, `fail` or `unknown`. Use `unknown` when you could not observe the behaviour; a guess is the one wrong answer.
4. Call `judge_replay_submit` with the verdict, a short reason, `judge_model`, `session_id`, and the ids of any lessons that changed your verdict.
5. Stop. Do not call `judge_replay_next` again in this session — the next task gets a fresh session.

## Mode B — weekly round (operator-level; needs the operator awake)
1. `judge_replay_prepare` on `select` while tuning; on `test` only to report a round. Never read test items otherwise.
2. When all tasks are graded: `judge_replay_score`. Report kappa with its interval, TPR/TNR, unknown rate, pass^k, per dimension, and whether the round passed.
3. If the round failed, say which gate line failed and stop; `manager_plan` will propose `freeze_lessons`.
4. Benefit gate: `lessons gate-prepare` creates two replays (without / with the candidate lessons); grade both with Mode A; `lessons gate-decide --apply` decides.

## Stop conditions
- A task whose artifact cannot be reached on either address → `unknown`, with the reason.
- More than 3 consecutive tool errors → stop and report.

## Output contract
Mode A: `submitted <task_id>: <verdict>`. Mode B: the metrics table and `ROUND PASSED|FAILED`.

## Evidence required to claim done
The tool result of `judge_replay_submit` (A) or `judge_replay_score` (B).
