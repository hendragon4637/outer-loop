---
name: operate-outer-loop
description: Hourly heartbeat and manager pass for outer_loop. Use when a scheduled task named heartbeat/ops-digest fires, or when asked "what needs attention in outer_loop". Reads one deterministic snapshot, plans from the alert catalogue, proposes or (only for the pilot project with rails green) executes allowlisted actions. Prints NO_ACTION when healthy.
---

# operate-outer-loop

Code gathers the facts, you judge and explain, an allowlist limits what you may do.

## Preconditions
- The outer_loop MCP server is reachable. If not: print `NO_ACTION: MCP_UNREACHABLE` and stop.
- If the current time is more than 90 minutes after this task's scheduled time (a catch-up run after sleep), print `NO_ACTION: STALE_CATCHUP (missed <time>)` and stop. Old missed runs are discarded by Desktop; do not try to redo them.
- Do not call any tool marked requiresUserInteraction.

## Steps
1. Call `list_triggers` (scheduled-tasks server) and keep the rows (id, name, enabled, last_run).
2. Call the MCP tool `ol_snapshot` with those rows as `triggers`. This is the only state you read; `manager_plan` recomputes the same snapshot, so the two always agree. Do not call per-project status tools to "double check".
3. Call `manager_plan` (same `triggers`) with `mode` = `assisted` (default) or `unattended` only if this task's prompt says the pilot project is `<name>`, and pass `pilot=[<name>]`.
4. If `decision` is `NO_ACTION`, print `NO_ACTION: <reasons>` and stop. Write nothing else.
5. For each action, in the order returned:
   - `class: execute` — carry it out with `manager_execute` (it refuses anything not planned as `execute` or not on the allowlist). Actions marked `delegated` are done by calling the named tool yourself (`start_backlog_draft` for `start_drafting`).
   - `class: propose` — add it to the digest as a proposal with the evidence. Never change state.
   - `class: escalate` — put it at the top of the digest.
6. Re-call `ol_snapshot` once after executing anything and confirm the alert is gone or reduced. If it is not, say so; do not retry in a loop.

## Decision table
See [alert catalogue](alert_catalogue.md). It is generated from `playbooks/alert_catalogue.json`; do not improvise rows.

## Stop conditions
- A PAUSE exists: only safe actions (pause, freeze) and escalations; everything else is a proposal.
- Any tool error twice in a row: stop and put the error in the digest.

## Output contract
`NO_ACTION: <codes>` or a digest: `ESCALATIONS`, `EXECUTED (with snapshot evidence)`, `PROPOSALS (need your approval)`. One line per item, project id first.

## Evidence required to claim done
For every executed action: the action name, the project, and the snapshot field that changed afterwards (e.g. `projects.alpha.lock: null`). No evidence, no "done".
