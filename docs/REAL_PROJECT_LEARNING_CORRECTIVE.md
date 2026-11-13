# PR #83 corrective changes

## Defects reproduced on the device and fixes

| Defect | Fix |
|---|---|
| HIGH-1: capture ran before `_rails_finish` and could raise, leaving the run lock held; disabled mode still did git/state work and added keys. | Capture is fully contained, returns `None` when disabled before any work, runs after `_rails_finish`; result keys, promotion records/logs and the ungated response are unchanged when disabled. Promoter capture goes through a contained helper; refusal receipts only for `SENSOR` and `VERIFY_FAILED`, with the candidate SHA as head. `learning_evidence` declared in `OuterLoopState`. |
| HIGH-2: reviewer identity could be supplied by the caller. | Graph rejects `_`-prefixed receipt keys and binds the authenticated client only from a parameter; run-derived findings are never independent. |
| HIGH-3: timestamp/budget-shifted retries created duplicate receipts; receipt and decision were not atomic; queries returned superseded decisions. | `milestone_kind` joins the key; `created_at` normalized to UTC; volatile fields excluded from replay equality; one `BEGIN IMMEDIATE` transaction; newest decision per receipt; strict limit/status validation. |
| Functional gap: no legitimate route to `candidate_eligible`. | Policy v2, trusted budget at decision time, `learning_findings` table and authenticated `real_project_learning_attach_findings` tool. |

Hardening: broader secret screen, strict reference charset, path-free short error strings.

## Limits

- Eligibility requires a verified milestone; escalated runs are not eligible by design.
- Decisions are computed at capture/attach time; raising the budget later does not retroactively change existing decisions (a duplicate capture keeps its first decision; a later attach recomputes with the then-current budget).
- `test_outcomes` is still unpopulated by the run and promotion hooks.
- Reviewer identity is the authenticated MCP client id; it does not prove the reviewer is distinct from the builder beyond existing token-role separation.
- Nothing here launches experiments, calls `quality_graph`/`principal_evolution`, or changes playbooks or promotion gates.
- No independent review of this change has been performed.

## Known limits

- Attach evidence refs are syntactically validated only. Reviewer authority is token possession: the reviewer id is a static client id and is not proof that the reviewer is distinct from the builder.
- An invalid `OUTER_LOOP_REAL_PROJECT_LEARNING_MODE` value yields a `recording_failed` result key rather than being inert. Only unset or `disabled` is inert.
- Promoter-path capture runs before the promotion lock release in its `finally` block (contained, never raises), unlike the node path, which captures after `_rails_finish`.
- List pagination keys on `(created_at, decision_id)`, so a superseded cursor may reorder equal-timestamp neighbours.
- Findings cannot be amended once attached, and at most 50 findings may be attached per receipt.
- The read tool opens or creates the FIES file, like `fies_status`.
- A receipt stored under the legacy v1 key is treated as a duplicate of the same milestone only when its stored `milestone_kind` matches; a different `milestone_kind` inserts a new receipt.
