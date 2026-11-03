# PR #33 — Evidence-quality overlay and Claude integration contract

Status: **draft / review required**. Base: master `f224e14850b8d59753f316672d584f42d7d350af`.

## Ownership and boundary

ChatGPT contributes evaluation-quality code and this append-only finding. Claude Desktop is the **central Principal and integration owner** for the factory and PR #34. This trial does not create a runtime dependency on ChatGPT.

This PR deliberately does **not** modify:
- `principal_continuation.py` governance, policy or agent controller;
- historical `gen-005/decision.json`, `results.json`, frozen criteria, hidden tests or FIES records;
- production playbooks, secrets, infrastructure or deployments.

## Contract for PR #34

Read `principal_evidence_quality.effective(evolution_dir, generation_id)` before considering a historical generation as promotion or confirmation evidence.

The return object contains:
- `status`: `unassessed`, `reviewed_informational`, `disputed`, or `unverifiable`.
- `eligible_for_confirmation`: boolean; **false** means the generation must not be used as positive evidence for confirmation or promotion.
- `blockers`: reason strings safe for a clearly escaped dashboard.
- `assessments`: review provenance and affected scenario/check groups.
- `note`: historical-vs-effective interpretation.

**Important:** `unassessed` and `eligible_for_confirmation: true` mean only that this *overlay* has not disqualified the generation. They do **not** establish scientific validity, independent authorship, sufficient replication, or satisfy any pre-existing gate. PR #34 must also retain all original gates. Reject `unverifiable` results; never treat missing/invalid review as proof of improvement.

Assessments are independent `evidence-quality/<gen-id>/<finding-id>.json` Git artifacts. `principal_evidence_quality.append()` creates new findings atomically and rejects replacement. Correcting an exclusion requires a separately reviewed governance process, not a silent delete or overwrite.

The Gen-005 finding `clock-rewind-oracle-defect` excludes the reported +0.0333 from evidence for improvement; historical computation remains `provisional`, `+0.0333`, `stop_budget`. Its offending group is `D-software_engineering-01-h3 / G_failure_injection`, with the specific clock-rewind test recorded in the references.

## What the integration does now

- The existing `principal_experiment.record()` looks up quality for prior confirmations and excludes disqualified generations.
- The optional `principal_experiment.export(..., evolution_dir=...)` decorates generation evidence and domain promotion blockers; the original FIES export is preserved.
- The dashboard publisher attaches the overlay whenever it has a repository evolution directory.
- The dashboard distinguishes historical provisional scores from evidence eligible to substantiate improvement; reference-v1 exports do not call disqualified positive results `better`.
- Original frozen test hashes, attestation and decisions remain unchanged.

## Testing and handoff

Suggested commands from repo root:

```sh
python3 -m unittest tests.test_principal_evidence_quality tests.test_principal_experiment tests.test_principal_gen_records tests.test_principal_dashboard_acceptance tests.test_principal_continuation
python3 -m unittest discover -s tests
```

This PR was authored through GitHub file operations; **tests were not run in the chat environment**. Claude should run the tests and inspect the generated dashboard before integration. Do not merge if compatibility or UI validation fails.

## Known limitations

- Assessments are authored judgments and must be reviewed independently; a hash match is not proof of a scientifically correct oracle.
- The overlay is Git-backed, not yet a universal live FIES event API.
- The assessment binds to frozen criteria SHA and known graded check identities, not to an externally signed attestation.
- Historical stored scores and the original `provisional` verdict are retained; callers must use effective quality eligibility for improvement claims.
- No attempt is made to repair or rerun Gen-005's frozen test.
- The existing same-model-family, single-draw and worker-isolation limitations persist.

## Future optional refinement

After Claude agrees on the contract: add a deliberate FIES `evidence_quality.assessment_recorded` event with immutable Git reference and include explicit oracle-ownership reviews, instead of treating Git metadata alone as scientific evidence. Do not duplicate already-stored research history.
