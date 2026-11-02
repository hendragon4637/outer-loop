# v20.7 Pilot Plan: Harness Optimization

**Pilot ID:** HOPT-SE-001  
**Domain:** Software engineering  
**Method:** Harness²-inspired Propose–Probe–Compose  
**Mode:** Evidence recording only; external execution  
**Default candidate budget:** 3 (hard maximum 5)

## Question

Does a narrowly scoped improvement to the software engineering specialist's execution harness produce reproducible held-out improvement over the pinned baseline without unacceptable regressions in correctness, security, reliability, cost or goal alignment?

## Hypotheses

- H1: tool/verification guidance can improve task completion and test quality.
- H2: task-specific instructions may improve performance on selected tasks but can overfit.
- H3: reusable experience is valuable only when its scope is supported by repeated evidence.

## Initial experiment design

Use 8–12 seed evaluation candidates as a *development/probe subset* only after curator review, and a separate held-out set with reviewed expected checks. The current seed v0.1 cases are candidate-needs-human-review, not gold; therefore they cannot alone support a benchmark claim. Until a reviewed held-out set exists, use the pilot only as a plumbing/integration test, not a performance study.

Candidate families:
1. Verification guidance: require explicit test selection, result interpretation and regression checks.
2. Tool guidance: improve tool selection, error handling and evidence capture.
3. Task decomposition: clarify planning, bounded execution and completion reporting.

Run each candidate and baseline with pinned task inputs and provider/model settings. Use fresh isolated workspaces and record actual run traces and costs. Repeat noisy tasks. Keep all failures and timeouts in the denominator.

## Gates

- No protected-component edits.
- All probes have task, harness, model/config, dataset and trace provenance.
- Candidate beats baseline on predeclared primary metric on held-out cases.
- No critical security/correctness/intent-alignment regression.
- Cost and latency remain within predeclared budget.
- Independent Outer Loop review passes.
- Human approval recorded before reusable experience publication or active harness change.

## Exit outcomes

`promising_needs_more_evidence`, `rejected`, `inconclusive`, or `human_approved_reusable_experience`. A pilot plumbing pass is not evidence of quality improvement.
