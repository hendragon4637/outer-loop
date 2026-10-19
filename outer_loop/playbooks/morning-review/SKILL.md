---
name: morning-review
description: Weekday morning review digest for the operator. Use when the morning-review task fires or the operator asks for the review queue. Ranks findings and labelling work so the operator's time box is spent where it changes outcomes. Proposes only.
---

# morning-review

## Preconditions
- `ol_snapshot` succeeds. Otherwise print `NO_ACTION: SNAPSHOT_FAILED`.
- This playbook never changes state; every item is a proposal.

## Steps
1. Call `ol_snapshot` then `manager_plan` (mode `assisted`).
2. Review queue, in this order and no more than the time box allows (default 20 items):
   1. conflicts from `golden_label_queue` (needs an adjudicator),
   2. `FINDINGS_AWAITING_REVIEW` items, already ranked unknown → low-confidence → rest,
   3. second labels needed to reach the next milestone (20 → 40 trusted items).
3. For each finding give: criterion, verdict (pass/fail/**unknown**), the judge's one-line reason, the artifact link, the lesson ids it cited. Do not argue for a verdict.
4. Add `ESCALATION_OBSERVATION` proposals and `curriculum_propose` targets (3–5 artifacts to find and label) if present.

## Output contract
`NO_ACTION: EMPTY_QUEUE` or the digest, capped at the time box. End with the milestone line: `labelled-and-trusted: <n>/<next milestone>`.

## Evidence required to claim done
The count of items listed equals the count in the queues you read; say if you truncated.
