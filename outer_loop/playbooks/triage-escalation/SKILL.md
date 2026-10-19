---
name: triage-escalation
description: Turn an ESCALATION observation or a failed scheduled run into a concrete proposal (connector, skill, config, or prompt fix). Use when manager_plan lists ESCALATION_OBSERVATION or SCHEDULER_NON_SUCCESS, or the operator pastes an escalation.
---

# triage-escalation

## Preconditions
- You have the observation text or the failed trigger's last run. Do not guess from the name.

## Steps
1. Classify: **infra** (network, sleep/skipped, rate limit, MCP unreachable), **prompt** (the task ran and did the wrong thing), **capability** (the maker needed a connector, skill or permission it lacks), **spec** (the task was ambiguous).
2. For `SCHEDULER_NON_SUCCESS`, `manager_plan` already gives a first-pass `classification` (infra|prompt); confirm or correct it from the run transcript.
3. Write one proposal: what to change, where (file/prompt/connector), the smallest change, and how you would verify it (name a scenario or a fixture).
4. Never apply it. Never edit a scheduled task's prompt. Never install a connector.
5. After the operator handles an observation, record it with `manager_mark_handled` so it stops reappearing.

## Output contract
`NO_ACTION: NOTHING_TO_TRIAGE` or one proposal per item: `class | change | evidence | verification`.

## Evidence required to claim done
Quote the line of the observation or the run output that justifies the classification.
