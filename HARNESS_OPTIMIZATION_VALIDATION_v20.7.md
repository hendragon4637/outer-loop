# Harness Optimization v20.7 — Validation Report

## Implemented

- Factory-owned Harness Optimization Engine with Propose → Probe → Compose → Evaluate → Independent Review → Human Authorization lifecycle.
- Editable-component allowlist and explicit rejection of guardrails, security/privacy/approval/evaluation policy, acceptance criteria, credentials, permissions and deployment policy.
- Candidate budget (1–5), required probe evidence before composition, explicit outcome states, trace and content-hash provenance.
- FIES append-only event capture for experiment creation, candidate proposals, probes, compositions, evaluations, review requests and experience publication.
- Reusable experience is immutable and requires an operator-supplied human approval reference.
- CLI commands for creating, proposing, recording probes, composing, evaluating, requesting review, publishing experience, inspecting and listing experiments.
- Software engineering pilot plan and illustrative baseline/candidate templates.

## Tests and checks

- `python -m compileall -q outer_loop/intelligence/harness_optimization.py outer_loop/cli.py`: passed.
- `python -m pytest -q tests/test_harness_optimization.py tests/test_fies_store.py tests/test_seed_dataset.py`: **15 passed**.
- Tests cover FIES event capture, candidate budget, protected component rejection, probe-before-compose, evaluation gates, human review gate and immutable experience publication.

## Not validated / not claimed

- Full repository test suite.
- Runtime CLI invocation through the complete application dependency graph (optional LangGraph dependencies may be absent).
- Any real model/provider execution or native Harness² adapter.
- Sandbox/container isolation, concurrent execution, remote Ubuntu deployment or subscription authentication.
- Any measured task-quality improvement. The seed v0.1 cases remain unreviewed candidates and are not gold/held-out truth.
- Human identity/approval authentication: the engine records an approval reference but does not authenticate the approver. Existing governance workflow remains authoritative.

## Release posture

**Experimental / opt-in.** Storage and governance plumbing is implemented and focused tests pass. Do not use as a production harness auto-optimizer. External probes must be executed in separately approved isolated environments and recorded with full provenance.
