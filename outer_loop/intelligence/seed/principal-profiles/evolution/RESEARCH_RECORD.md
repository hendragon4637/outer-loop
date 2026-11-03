# Principal self-improvement: autonomous continuation record (PR #30)

Status: experimental. No champion exists. Nothing here changes a production Principal profile, an evaluator policy, a credential or a deployment. A label in the registry is a research label, never a deployment.

This record continues PR #29 (master `47d864e`, checkpoint `cp-0002`, FIES experiment `4ee9f1be-2e7d-4a73-a2f5-0bfdb9e5de16`). It reuses the v21.1 lab and the 180-scenario pack; nothing was duplicated.

## What was added

| Need | Where |
|---|---|
| Result to next experiment, automatically (tie, regression, ceiling, variance, worker unavailable, failed job) | `principal_continuation.signals()` / `decide()`; first matching rule wins, order is the policy |
| Harder scenarios from observed weaknesses, with lineage to the 180-pack | `derive_scenario()` / `validate_derived()` (parent id + parent sha256, tags, level) |
| Criteria frozen before any arm; at least 3 matched pairs | `principal_experiment.freeze()` commit-reveal (hidden tests committed only as hashes), `frozen_intact()` checks git order |
| Evidence-driven versioned candidates with hypothesis, risks, rollback ref | `propose_candidate()` into the content-addressed write-once `Playbooks` registry |
| Automatic continuation and provisional champion under fixed governance | `GOVERNANCE` (+ sha256 frozen in each `FROZEN.json`); `authorize()` has no deploy action |
| Same-session exploratory mode kept, labelled non-independent | `decide()` labels `non_independent` unless an attestation verifies |
| Separate evaluator where genuinely isolated, never blocking | `grade()` on the AI device, `verify_attestation()` |
| Exploration gate decoupled from promotion gate | `exploration_gate()` vs `promotion_gate()`; protocol-only domains can explore, can never promote |
| Dashboard: evolution, confidence, regressions, hypotheses, coverage | `principal_dashboard.py` (static HTML, `evolution/dashboard.html`) |
| FIES ledger, hashes, lineage, checkpoints, reconciliation preserved | `record()` writes FIES events/experiments and a checkpoint; interrupted jobs stay `needs_reconciliation` |

## Findings (actual, in order)

| Gen | Candidate vs baseline | Result | Decision the frozen rules took |
|---|---|---|---|
| gen-001 (PR #29) | gen-001 addendum vs v0.3, 2 pairs | all 18 checks passed in both arms: tie, `inconclusive` | (pre-PR #30) |
| gen-002 | same pair, 3 harder derived scenarios | `provisional`, delta +0.075 | `confirm_on_fresh_scenarios` |
| gen-003 | same pair, 3 fresh harder scenarios (D03, D07, D10) | exact ceiling tie, delta 0.0, `inconclusive` | `escalate_difficulty` |
| gen-004 | **new** candidate (v0.3 + addendum on ambiguity bounding and atomic failure injection) vs v0.3, 3 fresh harder scenarios (D01, D04, D05) | `rejected`, delta -0.0333, one regression | `rollback_and_narrow` |
| gen-005 | **narrowed** candidate (v0.3 + addendum on ambiguity bounding only) vs v0.3, 3 fresh scenarios (D01, D07, D08), hidden tests graded on the AI device | `provisional`, delta +0.0333, no regressions, isolated evaluator | `stop_budget` |

What these mean, without spin:

- gen-002's +0.075 did not replicate. It came from secondary checks and a static-scan artefact, not from hidden-test groups. gen-003 on fresh scenarios gave delta 0.0.
- gen-003 hit a ceiling: every hidden group passed in all six arms. The checks could not separate v0.3 from the gen-001 candidate. Correctness is at ceiling across gen-002 and gen-003.
- gen-004 is a real negative result for the new candidate. D01: baseline 10/10, candidate 9/10 (fails `G_failure_injection`). D04: both arms fail `G_rollback`. D05: both pass. Own-test mutation kill rates were close and not part of the gate.
- Why the candidate failed: hidden test `test_audit_not_called_on_false_validation_or_idempotent_retry`. The candidate fired `audit` on an idempotent retry; the baseline did not. The candidate's own verification report named this as its riskiest reading. The contract left it open, so this is partly a contract-gap reading, not proof the addendum causes worse engineering. It is a regression on a frozen, critical check, and the frozen rule rejects it. The ambiguity-bounding addendum did not make this arm choose the safer reading.
- No candidate reached `experimental_champion`. No generation has the isolated evaluator plus 2 confirming fresh generations the promotion gate needs.
- gen-005 (the narrowed hypothesis) ran. D01: baseline 9/10, candidate 10/10. D07 and D08: 10/10 in both arms. The +0.0333 delta rests on one check, `test_confirm_failure_keeps_the_hold_active` in `gen-005/frozen/hidden/hidden_d01.py`. That test sets the clock to 10, then back to 0, and expects a confirm to succeed. The contract never promises a monotonic clock, and the baseline purges expired holds on read, so it fails after the rewind. This is a defect in the hidden test, not a point for the narrowed rule. The frozen test was not edited. Read gen-005 as: no demonstrated gain, no regression, both arms at ceiling on every other check.
- Both gen-005 arms pass `G_effect_once` in all three scenarios. v0.3 already picks the no-emit reading, and the gen-004 regression did not reproduce for the narrowed candidate. The candidate targets the known failing reading, so a pass there is partly teaching to that failure.
- The governance budget (4 generations per run) is now spent, so the frozen rules stopped the loop (`stop_budget`). No champion exists. The verdict is `provisional` because the evaluator was isolated but one principal and one model family run everything.

## Corrections made during the run (disclosed)

- gen-003 was recorded with confidence band `high`. That was an overclaim: every check passed in both arms, so the checks cannot discriminate. `confidence()` now caps a ceiling result at `medium` (test `test_ceiling_tie_is_capped_at_medium`). The stored gen-003 `decision.json` keeps the original `high` on purpose, so the correction stays visible; a test pins that.
- An evidence line first said 12 workers; it was 6 gen-003 workers plus the gen-002 D08 crash-restart path. Fixed before freeze.
- gen-004 hidden-test transfer to the AI device was corrupted once (CRC error). It was resent in 3000-character chunks with a per-chunk sha256, then the archive hash and each hidden file hash were checked against the frozen commitments before any grading. Nothing was graded on bad data.
- gen-004 candidate was compared with v0.3, not with the gen-001 candidate, because the registry allows one bounded addendum per generation (no stacking on a parent that already has one). The new candidate is a sibling of the gen-001 candidate.

- gen-005 disclosure: the hidden-test defect above was found after grading, while reading the one differentiating failure. It is recorded here and in the dashboard limitations. The verdict, delta and decision stay as the frozen rules computed them.

## Limits (carry these into any reading of the numbers)

1. One human principal and one model family operate the executor, test author and evaluator. Attestation is unsigned: it proves hash bindings and a different host, not independence of the author.
2. Workers were told, not mechanically forced, to read only their two input files.
3. One draw per arm; no variance estimate. Confidence is `medium` at best.
4. The derived scenarios, oracles, hidden tests and candidate text were written by the same parent session. Reference solutions only prove the tests are satisfiable. Some ambiguity tests accept either of two readings (for example D05 allow and deny overlap).
5. The 180 scenarios are public. Non-software domains have no executable oracle: protocol-only evidence can never promote them.
6. Arms ran in parallel, so the pre-registered order is nominal.
7. Hidden-test mutation sweeps: D01 8/9 killed (survivor: removing the lock, hidden by the GIL), D04 9/10 (survivor: no busy timeout), D05 11/11.
8. The adherence `unverified_list` regex only counts `-` and `*` bullets.
9. No other domain was explored. UX, data science and research stayed at `not_evaluated`.

## Reproduce

```
# integrity of the record (hashes, freeze order, attestation, decision replay)
python3 -m unittest tests.test_principal_gen_records tests.test_principal_continuation tests.test_principal_experiment

# re-grade a generation on an evaluator host (hidden tests held outside the repo)
python3 -m outer_loop.intelligence.principal_experiment grade   <gen-dir> --private <dir with hidden_*.py>
python3 -m outer_loop.intelligence.principal_experiment record  <gen-dir> --base-dir <home> --registry <home>/principal-evolution/registry \
        --pack outer_loop/intelligence/seed/principal-profiles/campaigns/progressive-180-v1 --state <home>/principal-evolution/state --out <out>
python3 -m outer_loop.intelligence.principal_dashboard <out>/evolution.json <out>/dashboard.html
```

The gen-004 hidden tests were revealed after grading (`gen-004/frozen/hidden`); their sha256 equal the commitments in `gen-004/FROZEN.json`. The oracle reference solutions (`gen-004/oracle`) were revealed too but were never committed to in advance: they only show the tests are satisfiable.

## Artifacts per generation

`profiles/` (baseline, candidate), `scenarios/` (derived, with parent lineage), `frozen/` (contracts, criteria, revealed hidden tests), `FROZEN.json`, `arm-sources/` + `ARMS.json` (sealed worker output), `results.json`, `attestation.json`, `decision.json`, `export/` (`evolution.json`, `dashboard.html`).
