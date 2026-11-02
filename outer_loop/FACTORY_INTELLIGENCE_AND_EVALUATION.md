# Factory Intelligence and Evaluation System (FIES)

**Status:** v20.4 implementation design and initial local implementation  
**Scope:** cross-domain evidence capture, dataset lifecycle, expert assessments, evaluation experiments, and safe factory optimization.

FIES is a supporting subsystem. It does not replace the Inner Loop's build/verify/repair/automatic-promotion cycle, the Outer Loop's independent audit, or Goal Convergence. It supplies durable evidence to all three and provides controlled experiments for improving factory configuration.

## 1. What is required

A persistent evaluation and learning data lifecycle is required for systematic improvement. A large synthetic dataset is not required before operation. Capture real execution and outcome evidence first; curate high-value cases; generate synthetic cases only to close measured coverage gaps.

Keep these collections logically separate:

1. **Execution/trajectory events:** run starts, submissions, tool/runtime events, retries, verification, audit, promotion, user feedback, and later outcomes.
2. **Evaluation/regression datasets:** versioned reusable cases with explicit purpose, inputs, expectations/rubrics, provenance, and review status.
3. **Expert assessments:** independent, dimension-specific judgments, confidence, expertise, evidence, assumptions, objections, revisions, and adjudication.
4. **Reference/outcome evidence:** tests, empirical results, accepted deliverables, user acceptance, and verified external references.
5. **Synthetic candidates:** generated scenarios with synthetic provenance, independently validated expected outcomes, and leakage controls.

An event is not automatically a dataset case; an agent answer is not ground truth; agreement is not correctness.

## 2. Agreement and heterogeneous expertise

Reviewers assess independently before seeing peers' conclusions. Each assessment identifies its domain/expertise scope and a specific quality dimension. The system classifies disagreement as factual, methodological, interpretive, preference-based, risk-related, or caused by missing evidence.

Use a structured sequence: independent assessment → evidence comparison → targeted critique → independent reassessment → adjudication or explicit unresolved divergence → later outcome verification.

Do not aggregate different dimensions into one vote. Report raw agreement and decision distributions descriptively; use chance-corrected measures (for example, Krippendorff's alpha) only when the label scale and sample size support them. Track confidence calibration separately. Keep minority objections and original assessments immutable. A majority cannot waive safety, legal, ethical, or human-authority requirements.

## 3. Dataset lifecycle

1. Define objective, capability, domain, intended use, evaluation unit, and acceptance criteria.
2. Capture approved execution events and verified outcome references.
3. Redact secrets and personal/sensitive data; check licenses, consent, retention, and access.
4. Normalize schema, deduplicate, validate provenance, and inspect data quality.
5. Annotate expectations/rubrics; obtain independent review and adjudicate ambiguous labels.
6. Split by source/project/time/group to prevent near-duplicate leakage. Keep a locked holdout set.
7. Publish immutable dataset versions with manifest, content hash, dataset card, split policy, label provenance, and known limitations.
8. Run evaluation and compare candidate changes against a baseline on the same dataset version.
9. Promote only after gates and authorized human review; preserve all historical results.
10. Monitor drift, add new cases, re-review stale references, and retire or restrict datasets without erasing lineage.

### Minimum case contract

Every published case must have `case_id`, `source.type`, and `inputs`. Expectations may be null when the case is exploratory, but such a case cannot be represented as a gold/ground-truth test until reviewed. Store artifact and trace references rather than copying large artifacts into JSONL. Record whether a case is real, synthetic, transformed, or expert-authored.

### Split policy

Use train/development/validation/test only when there is a genuine training or tuning task. For ordinary evaluation, use a development set and a separately controlled holdout. Split by underlying project, source, task family, or time—not random rows alone—when related examples could leak. Do not use the locked holdout to tune prompts, rubrics, routing, or code. Rotate or refresh a holdout only through a documented version change.

## 4. Evaluation dimensions

Use domain-specific scorecards and report at least:

- Correctness / verified outcome.
- Requirement and goal-intent coverage.
- Evidence quality and traceability.
- Domain-method validity.
- Reproducibility and robustness.
- Safety, privacy, and policy compliance.
- Human/user acceptance where relevant.
- Specialist routing and handoff quality.
- Cost, latency, and resource consumption.
- Regression rate and uncertainty calibration.

Use deterministic checks wherever possible. Use LLM-as-judge only with explicit rubrics, pairwise or reference-guided scoring where suitable, and continuous calibration against independent human labels. A model must not be the sole judge of its own output.

## 5. Optimization experiment contract

Every proposed change must name:

- Hypothesis and targeted failure mode.
- Baseline and candidate code/config/profile versions.
- Dataset and evaluator versions.
- Primary metric and guardrail metrics.
- Minimum practical improvement and acceptable regression bounds.
- Reproducibility details, resource/cost budget, and stopping conditions.
- Required human approver and rollback plan.

Run deterministic unit/integration/security tests first, then domain regression, then held-out evaluation. A candidate is not an improvement if it raises agreement while reducing correctness, evidence quality, user acceptance, or safety. Changes that improve one domain but regress another require explicit trade-off review.

## 6. Initial implementation

`outer_loop/intelligence/store.py` provides a standard-library SQLite WAL store and immutable JSONL dataset snapshots. It supports append-only event capture, candidate-case drafting from events, expert assessments, descriptive agreement reports, experiment records, and a hard approval gate requiring declared checks to pass. CLI entry points are exposed under `outer-loop fies`.

The current CLI instruments project initialization, Inner Loop run start/submission, evaluation-plan submission, and user observations on a best-effort basis. Telemetry failures are surfaced as warnings and do not interrupt production work. Other runtime/tool events should call `FIESStore.record_event` through the same adapter contract as integrations are added.

The initial agreement report is deliberately descriptive. It does not calculate Krippendorff's alpha, infer expertise weights, or declare correctness. Those require validated label scales, sufficient multi-rater data, and independently verified outcomes.

## 7. CLI examples

```bash
# inspect the store
outer-loop fies status --base-dir ./outer-loop-home

# append a manually captured outcome event
outer-loop fies event artifact.outcome \
  --payload '{"result":"accepted","domain":["data-science"],"evidence":["report/test-results.json"]}' \
  --project-id analysis-project --run-id analysis-project/run-3

# export unreviewed candidates from events; this does not publish a dataset
outer-loop fies dataset-draft-from-events \
  --output ./curation/factory-candidates.json --base-dir ./outer-loop-home

# after redaction, enrichment, independent review, and adjudication:
outer-loop fies dataset-publish factory-core 1.0.0 \
  --purpose "Core factory workflow regression" \
  --file ./curation/factory-core-reviewed.json

# record independent expert judgments
outer-loop fies assess --case-id case-001 --reviewer ds-principal \
  --expertise statistical-methods --dimension statistical-validity \
  --decision conditional_accept --confidence 0.82 \
  --evidence-json '[{"ref":"artifact/report.md#methods"}]'

outer-loop fies agreement case-001 statistical-validity
outer-loop fies experiments --base-dir ./outer-loop-home
```

Experiment gate JSON must explicitly declare required checks, for example:

```json
{
  "required_checks": ["unit_tests", "integration_tests", "security_scan", "domain_regression", "heldout_eval", "rollback_ready"],
  "checks": {
    "unit_tests": true,
    "integration_tests": true,
    "security_scan": true,
    "domain_regression": true,
    "heldout_eval": true,
    "rollback_ready": true
  },
  "regression_detected": false
}
```

Approval records human authorization; it does **not** deploy code. Deployment remains a separate, controlled release operation.

## 8. Privacy and data governance

- Never capture API keys, OAuth/session tokens, SSH keys, passwords, or provider subscription credentials.
- Prefer references, hashes, and redacted excerpts over raw prompts, complete private documents, or entire workspaces.
- Define retention and access by data classification. Restrict sensitive datasets; do not place them in public Git repositories.
- Record source, license, consent/authority, and allowed use. Do not assume that accessible data is licensed for training or redistribution.
- Do not silently use user content for model training or fine-tuning.
- Keep deletion/restriction workflows compatible with legal and contractual obligations while retaining non-sensitive audit metadata where allowed.

## 9. What FIES does not do

FIES does not fine-tune models, autonomously change production prompts, modify its own source code, promote artifacts, or install tools. It does not make a benchmark score a substitute for expert review. Those actions require separate, tested, and explicitly authorized workflows.

## 10. Research references

- OpenAI, Evaluation best practices: https://developers.openai.com/api/docs/guides/evaluation-best-practices
- OpenAI, Evaluate agent workflows: https://developers.openai.com/api/docs/guides/agent-evals
- SWE-bench Verified: https://www.swebench.com/verified.html
- SWE-bench Pro V2 (2026): https://labs.scale.com/leaderboard/swe_bench_pro_public_v2
- Darwin Gödel Machine (2025): https://arxiv.org/abs/2505.22954
- METR, task-completion time horizons: https://evals.alignment.org/time-horizons/
