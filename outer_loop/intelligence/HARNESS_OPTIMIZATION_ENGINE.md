# Harness Optimization Engine (v20.7)

## Decision

The factory adopts the Harness²-inspired **methodology**, not the upstream repository as a runtime dependency. The factory-owned engine is an optional, reversible experiment ledger. It records Propose → Probe → Compose → Evaluate → Independent Review → Human Authorization. It does not execute agents or select production harnesses automatically.

## Scope and authority

Editable candidate components: `system_prompt`, `task_instructions`, `tool_guidance`, `memory_guidance`, `subagent_guidance`, `skills`, `scripts`, and `plugins`. Protected components include guardrails, security/privacy/approval/evaluation policies, acceptance criteria, credentials, permissions and deployment policy. Protected controls are outside the candidate editing API. The optimizer has no execution, adoption, push, merge or deployment authority.

A caller records externally executed probes with run ID, input hash, candidate harness hash, outcome, metrics and trace reference. Every probe must be reproducible and isolated by the executor. The manager itself deliberately does not invoke shell commands, model APIs or tools.

## FIES integration

All experiment lifecycle transitions emit append-only FIES events (`harness.*`). Experiment JSON files preserve full candidate/probe/evaluation detail. Reusable experiences are immutable, scoped, and only published after a human approval reference is supplied. That reference is an audit pointer, not cryptographic proof of authorization; production adoption must still use the existing approval/GitHub controls.

## Pilot procedure: software engineering

1. Select a fixed task and converged goal version; pin dataset ID/version and baseline harness content.
2. Create an experiment with a small budget (default 3; maximum 5 candidates).
3. Propose distinct, narrowly scoped changes.
4. Execute each probe externally in a fresh isolated worktree/container with no production secrets; use identical task inputs and fixed model/provider settings where possible.
5. Record hashes, run IDs, outcome, metrics, cost and trace reference. Failed/timeouts/errors must be recorded as failures, never success.
6. Compose only candidates with probe evidence.
7. Evaluate baseline and composed candidate on a held-out dataset with explicit checks (correctness, tests, security, regression, goal alignment, cost as applicable).
8. Request independent review; obtain human authorization through the existing governance workflow.
9. Publish scoped experience only after approval. Do not automatically overwrite a specialist's active harness.

## Evaluation rules

- Development/probe tasks and held-out evaluation tasks must be disjoint.
- Hash task input, baseline, candidate harness, model configuration, evaluator and dataset version.
- A score increase is insufficient if critical checks regress.
- Do not compare runs with materially different model/provider settings without recording the difference.
- Avoid evaluator leakage and self-grading; use independent evaluators and human review for subjective quality.
- Track quality, reliability, security, intent alignment, latency and cost; do not collapse all into one score.
- Require repeat runs for noisy tasks before claiming a robust improvement.

## CLI

Commands are under `outer-loop fies`:

- `harness-create`
- `harness-propose`
- `harness-probe-record`
- `harness-compose`
- `harness-evaluate`
- `harness-review-request`
- `harness-experience-publish`
- `harness-inspect`
- `harness-list`

The CLI accepts JSON files for structured inputs. The implementation is storage and governance plumbing, not a ready-to-run Harness² executor. No provider API is called by these commands.

## Known limitations

- No native upstream Harness² executor adapter is included.
- No automatic candidate generation, parallel scheduling, model calls, sandbox/container orchestration, or benchmark download is included.
- External probes must be executed by a separately approved runner and recorded.
- Human approval references are supplied by the operator; the engine does not authenticate approvers.
- Full production deployment, CLI runtime with optional graph dependencies, Ubuntu service integration and provider-specific authentication remain to be validated.

## Included pilot templates

`harness_optimization/templates/software_engineering_baseline.v1.json` is an illustrative baseline only. `candidate_verification_guidance.v1.json` and `candidate_tool_guidance.v1.json` are candidate edits, not pre-validated improvements. Do not treat their inclusion as evidence that they outperform the baseline.

Example setup (from the repository root):

```bash
outer-loop fies harness-create \\
  --name "SE harness pilot" --task-ref "task-set:se-pilot-01" \\
  --goal-version "goal-v1" \\
  --baseline-json outer_loop/intelligence/harness_optimization/templates/software_engineering_baseline.v1.json \\
  --dataset-id "factory-se-pilot" --dataset-version "0.1" --domain software_engineering --budget 3
```

Then use `harness-propose` with one candidate JSON file, execute it through an independently approved isolated runner, record the probe, compose, evaluate against a separate held-out dataset, and request review. Consult `HARNESS_OPTIMIZATION_PILOT_v20.7.md` before claiming results.
