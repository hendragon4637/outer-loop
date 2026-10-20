# Scheduler prompt patches

**Applied 2026-10-20 to all 7 outer_loop scheduled tasks** (cron and enabled/disabled state unchanged; the
manual task is still enabled, the rest were already disabled). Added text is wrapped in `[L7 ...]` / `[/L7 ...]`
markers so it can be removed mechanically. Non-additive edits, for rollback: the crash-retry sentence in
the opencode and manual forward tasks (it matched "MCP server process restarted"; now also matches a lost
worker / expired lease), the ops digest STEP 1 (36-hour window replaced by `ol_snapshot` + `manager_plan`)
and STEP 2 (health facts added), "five independent scheduled tasks" reworded, and the Claude Desktop
forward tasks' STEP 3 (`promote_from_github` refusal handling, required `make test`). Audit cycle: judging
block added before STEP 6, STEP 7 findings carry judge provenance, then `authority_decide` (advisory).
Not applied: the "fresh subagent per dimension" judging of section C below (unverified that subagents of a
Desktop scheduled session can reach the MCP tools); the audit cycle grades criterion by criterion in one
session instead, so independence between criteria is weaker.

The original text below is kept for reference.

---

(historical header) text only, before it was applied:

These are insert/replace blocks for the existing scheduled-task prompts. I did
not apply them: all outer_loop triggers were disabled when this was written, and
I only had the ops-digest and the two forward-cycle prompts in front of me, not the
audit-cycle prompt's exact wording. Anchor each block by step name, review it,
then apply with `update_trigger` yourself. Keep the old prompt text so you can roll back.

## A. PREFLIGHT — insert at the very top of every outer_loop prompt (forward cycles, audit-cycle, ops-digest, new tasks)

```
PREFLIGHT (do this before anything else; it costs one call):
1. Catch-up guard. If you can tell this firing is more than 90 minutes after its
   scheduled time (the computer slept through it), end the session with
   "NO_ACTION: STALE_CATCHUP" -- do not try to redo missed work.
2. Call rails_snapshot(). If it shows `paused` or `decision` is NO_ACTION for a
   GLOBAL reason (PAUSED, WIP_CAP, DAILY_BUDGET), end the session with
   "NO_ACTION: <reason codes>". Print the codes; do not improvise around them.
3. Ignore any project whose id starts with "_" (for example _policy). It is
   infrastructure, never a project to run, draft for, or audit.
```

## B. Forward cycles (all four) — STEP 1, add to the selection rule

```
Only consider a project if rails_snapshot().projects[<id>].admit is true. If it
is false, skip it and note the reason codes (LOCKED, BREAKER_OPEN, DEDUP, ...).
If bootstrap_run_from_backlog (or any start) returns a rails refusal
[PAUSED|LOCKED|WIP_CAP|DEDUP|BREAKER_OPEN|DAILY_BUDGET], that is a normal
outcome, not a failure: end with "NO_ACTION: <code>". Do not retry in a loop and
do not start a different project to get around it.
```

## C. audit-cycle — judge procedure (replaces the grading steps, "STEP 5–7" in the prompt as I last saw it)

Prerequisite: Gate 1 applied (`judge_prompt_get`, `policy_lessons_for_judge`, and
`northstar_audit_submit_findings` accepting the provenance fields).

```
JUDGING (one dimension = one fresh judge; never grade two dimensions in one context):
1. judge = judge_prompt_get()   -> keep `version`, `sha`, `text`.
2. snapshot = policy_snapshot(project_id)   -> keep the id; pin every finding to it.
3. For each acceptance criterion needing browser grading, grouped by dimension:
   a. lessons = policy_lessons_for_judge(project_id, dimension, snapshot)
   b. Judge it in a FRESH subagent (Agent tool) that receives ONLY: the judge prompt
      text, the criterion statement, anti_criteria, the artifact URL / commit, and
      `lessons.text`. It must not receive other criteria, earlier verdicts, or the
      maker's reasoning.
   c. The subagent returns verdict `pass` | `fail` | `unknown` (unknown = it could not
      observe the behaviour; a guess is the one wrong answer), a short reason, the
      evidence it observed, and the lesson ids that changed its verdict.
4. Submit with northstar_audit_submit_findings, each finding carrying: verdict,
   reason, judge_model, judge_prompt_version (= judge.version), policy_snapshot
   (= snapshot), dimension, session_id, and cited lesson ids.
5. Never write a pass for an unknown. An `unknown` is reported as "could not be
   judged", not as a failure of the criterion.
```
Unverified: whether subagents spawned from a Desktop scheduled session count as
"fresh" and can reach the outer_loop MCP tools. If not, run one dedicated
per-dimension task instead and have the audit-cycle only enqueue the dimensions.

## D. ops-digest — replace STEP 1 (gather) with the snapshot

```
STEP 1 -- gather. Call list_triggers, then ol_snapshot(triggers=<those rows>) and
manager_plan(mode="assisted", triggers=<same rows>). Use ONLY the plan's
ESCALATION_OBSERVATION and SCHEDULER_NON_SUCCESS actions plus anything with
class "escalate". Skip the 36-hour window heuristic: after you propose an
observation, call manager_mark_handled so it stops reappearing.
```
STEPS 2–4 (quiet end when nothing new; proposals only; PushNotification only when
there is something) stay as they are.

## E. New tasks — prompts are one line each ("Follow the <name> skill."); see OPERATIONS.md §4

Start every new task with permission mode `default`, press **Run now** once and approve
prompts. Do not create them with automatic approval until you have watched a clean run.

## F. Rollback

Each patch is an insert or a replace of one named step. Keep the pre-patch prompt
text in a file before applying; reverting is `update_trigger` with that text. Pausing
everything while you do this: `outer-loop rails pause "editing prompts"`.
