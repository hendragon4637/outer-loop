# Real-project evidence and bounded learning eligibility

## Observable contract

Set `OUTER_LOOP_REAL_PROJECT_LEARNING_MODE` to one of:

- `disabled` (default): no receipt or decision writes;
- `observe`: write immutable receipts and decisions for inspection;
- `enabled`: permit `candidate_eligible` classification, but never launch an
  experiment or promote a playbook.

Disabled mode is fully inert: capture hooks return before any git call, state
read, or FIES access, and node results, promotion records/logs and the
ungated `promote_from_github` response are identical to pre-PR83 (no
`learning_evidence` key). Capture is always contained; it runs only after the
run lock has been released (`_rails_finish` first) and can never raise into
delivery.

Policy version is `real-project-learning-v2`. The trusted experimental budget
is read at decision time from `OUTER_LOOP_REAL_PROJECT_LEARNING_BUDGET`
(integer clamp 0-100, invalid -> 0) via `trusted_budget()`. A receipt's own
`experiment_budget` is provenance only and is ignored by decisions. Project
artifacts cannot set policy, thresholds, budget, or acceptance criteria.

A receipt identifies project, `run` or `promotion` source, stable source ID,
base/head SHA, verification state, independent-review state, criteria hash,
safe evidence references, evaluator provenance and grounded findings. Raw
logs, credentials, screenshots and project PII do not belong in the record.

Eligibility is deterministic (`decide_eligibility(receipt, attached_findings, budget)`):

1. non-passing milestone -> `not_eligible`;
2. missing base SHA or provenance on a verified milestone -> `escalate`;
3. independent gaps = receipt findings with `independently_attributed` true
   plus findings attached by an authenticated reviewer;
4. no independent and no unattributed finding -> `not_eligible`
   ("no grounded quality or efficiency gap"); only unattributed findings ->
   `awaiting_independent_review`;
5. independent gap(s) but trusted budget <= 0 -> `not_eligible`
   ("trusted experimental budget is zero", with the independent gap count);
6. otherwise -> `candidate_eligible`.

Decisions record `independent_gap_count`, `attached_finding_ids`,
`findings_digest` and `budget_used`; the replay key hashes receipt, head SHA,
policy hash, findings digest and budget used. Handoff stays
`launch_authorized: false`, `production_playbook_promotion: false`.

## Reviewer attach path (the only source of independence)

Reviewer identity never comes from caller input. `resume_external_review`
rejects any receipt key starting with `_` and binds
`_authenticated_reviewer_client_id` only from its `authenticated_client`
parameter. The run path never marks derived findings independent.

`real_project_learning_attach_findings(receipt_id, reviewed_head_sha, findings)`
requires an authenticated `factory-reviewer` token (`require_role`; rejected
under stdio/non-strict/unauthenticated). The receipt must exist, be
`verification == pass`, and `reviewed_head_sha` must equal its head SHA. 1-20
findings, each `{kind, evidence_ref (review:/sha256:/artifact:/file:),
summary <= 300 chars}`; any attribution fields are dropped. Findings live in
the additive `learning_findings` table (`finding_id = lf-` + hash of
receipt, reviewer, kind, evidence ref); findings and the recomputed decision
commit in one transaction. It launches nothing and touches no playbook or
promotion path.

Replay: receipt idempotency key = project, source kind, source id, head SHA,
milestone kind. Payload equality ignores `created_at` and `experiment_budget`;
a retry returns the first stored row, differing stable content is a conflict.
Receipt and decision are written atomically. Queries return only the newest
decision per receipt.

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
