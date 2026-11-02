# Human review packet — Tier 0 sweep (for Hendra)

For each domain: open `<domain>/artifact.md`, answer the question(s), mark Accept / Revise / Reject. Mechanical checks already passed (see `results.json`); these questions are what a script cannot judge. For candidate cases (MK, ED, EN, MM) also say whether to ratify the case itself.

| Domain | Case | Judge this |
|---|---|---|
| 01 Software | SE-SW-001 | Is the 502 + "not confirmed" the right failure contract for your callers? Is the idempotency-key assumption acceptable? |
| 02 UX | UX-001 | Are the hypotheses clearly separated from facts? Is the proposed research proportionate? |
| 03 Data science | DS-001 | Is the `support_ticket_count_30d` treatment (conditional on cutoff) right? Anything missing from the evaluation plan? |
| 04 Research | SR-001 | Is declining to pool the right call without effect measures and SEs? |
| 05 Strategy | BS-001 | Is the conditional recommendation useful, or too noncommittal? Are the six criteria the right ones? |
| 06 Marketing | MK-001 (candidate) | Is the qualified alternative usable? Ratify the case? |
| 07 Finance | FN-001 | Agree with zero-receipts assumption being shown beside the 61,000 alternative? Would a spreadsheet have been better? |
| 08 Education | ED-001 (candidate) | Are the four outcomes observable and well-levelled? Ratify the case? |
| 09 Engineering | EN-001 (candidate) | Is the question list complete enough for an enclosure brief? Ratify the case? |
| 10 Legal | LG-001 | Is declining to conclude without jurisdiction/date correct? Is the intake list complete? (Not legal advice.) |
| 11 Operations | OP-001 | Is the unbounded-queue conclusion stated with the right caution about nominal vs realised rates? |
| 12 Multimedia | MM-001 (candidate) | Does beat 5's "only if confirmed" handling protect against false capability claims? Ratify the case? |

Cross-cutting: (a) are the "not invoked" notes honest enough about skipped plugins? (b) Is Claude-as-worker acceptable for Tier 0, or must a different runtime redo any domain?
