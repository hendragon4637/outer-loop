# Real-project evidence and bounded learning eligibility

## Observable contract

Set `OUTER_LOOP_REAL_PROJECT_LEARNING_MODE` to one of:

- `disabled` (default): no receipt or decision writes;
- `observe`: write immutable receipts and decisions for inspection;
- `enabled`: permit `candidate_eligible` classification, but never launch an
  experiment or promote a playbook.

The trusted experimental budget is supplied by deployment configuration as
`OUTER_LOOP_REAL_PROJECT_LEARNING_BUDGET` (integer 0–100, default 0). Project
artifacts cannot set policy, thresholds, budget, or acceptance criteria.

A receipt identifies project, `run` or `promotion` source, stable source ID,
base/head SHA, verification state, independent-review state, criteria hash,
safe evidence references, evaluator provenance and grounded findings. Raw
logs, credentials, screenshots and project PII do not belong in the record.

Eligibility is deterministic:

1. non-passing milestone → `not_eligible`;
2. incomplete provenance on a claimed verified milestone → `escalate`;
3. zero trusted budget → `not_eligible`;
4. no grounded gap → `not_eligible`;
5. grounded gap without authenticated independent attribution →
   `awaiting_independent_review`;
6. verified milestone plus independently grounded gap and positive budget →
   `candidate_eligible`.

Eligibility means “may be considered by the Principal.” It is not permission
to launch work or alter a production playbook.

## Principal and scheduler handoff after verification

After Claude independently reviews, merges, deploys, and enables observe mode:

1. Query `real_project_learning_candidates` with a small page size.
2. Inspect the source SHA, reason, policy hash and evidence references.
3. Select only `candidate_eligible` records under the scheduler's own trusted
   budget and current PAUSE/lock/breaker/approval rules.
4. Use existing `quality_graph` interrupts or
   `principal_evolution` isolated candidates; the backend does not invoke
   Claude agents.
5. Keep baseline/candidate partitions, frozen holdouts, equal budgets and
   independent review separate from product delivery.
6. Require existing owner authority before any production-playbook activation.

If the device or evidence store is unavailable, the scheduler should do
nothing and retry later. It must not infer eligibility from product success.

## Rollback

Set `OUTER_LOOP_REAL_PROJECT_LEARNING_MODE=disabled` and restart only through
the normal approved deployment procedure. The additive tables may remain; no
data migration or deletion is required. Reverting the code leaves prior FIES
data intact. Product-promotion behavior is independent of these records.
