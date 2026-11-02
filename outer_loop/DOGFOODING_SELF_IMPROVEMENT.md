# Dogfooding the Factory: Safe Self-Improvement Operating Model

**Status:** v20.4 operating design  
**Objective:** use the factory to build, test, audit, and improve the factory itself without allowing an unverified agent to rewrite its own production controls.

## 1. What dogfooding means here

Dogfooding is not an agent repeatedly asking itself whether it is good. It means the factory executes real, bounded engineering work on its own repository using the same goal discovery, specialist routing, Inner Loop, verification, promotion, Outer Loop audit, evidence capture, and release procedures it offers to other projects.

The factory becomes a demanding internal customer and a continuously evaluated product. Its own repository, deployment scripts, domain packs, policies, and user workflows become first-class projects with explicit goals and acceptance criteria.

## 2. Three levels of self-improvement

### Level A — Operational learning (safe default)

Collect traces, failures, outcomes, human feedback, and expert assessments. Improve dashboards, failure taxonomies, evaluation coverage, and recommendations. This level does not change production behavior.

### Level B — Candidate improvement (controlled automation)

The factory may draft code, tests, prompts, skills, routing rules, docs, dataset updates, and configuration changes in an isolated worktree/branch. It runs tests and evaluations, creates a reviewable diff, and submits a promotion proposal. It cannot merge or deploy itself.

### Level C — Authorized release (human-controlled)

A designated maintainer reviews evidence, security implications, migration/rollback plan, and evaluation results. Only after explicit approval may a separate release process merge, publish, or deploy. Production credentials and protected branches are not available to the autonomous worker.

Do not enable autonomous self-modification of production code, evaluator definitions, acceptance thresholds, policy rails, credentials, or deployment authority.

## 3. Dogfooding loop

```text
OBSERVE FACTORY USE
  -> CAPTURE TRACE / OUTCOME / USER FEEDBACK
  -> CLASSIFY FAILURE OR OPPORTUNITY
  -> CREATE INTERNAL GOAL + VERSIONED SPEC
  -> ROUTE TO RELEVANT PRINCIPALS / SPECIALISTS
  -> BUILD CANDIDATE IN ISOLATED WORKTREE
  -> RUN UNIT / INTEGRATION / SECURITY TESTS
  -> RUN FACTORY REGRESSION DATASETS
  -> RUN DOMAIN + CROSS-DOMAIN EVALUATION
  -> INDEPENDENT OUTER LOOP AUDIT
  -> HUMAN RELEASE REVIEW
  -> MERGE / DEPLOY VIA SEPARATE RELEASE PIPELINE
  -> MONITOR / ROLLBACK IF NECESSARY
  -> ADD VERIFIED LESSONS AND REGRESSION CASES
```

Every iteration must produce a durable evidence bundle: goal/spec version, code commit, agent/runtime versions, tool versions, dataset/evaluator versions, test results, artifact hashes, audit result, approvals, and rollback reference.

## 4. What the factory should improve about itself

Prioritize improvements that can be measured and safely rolled back:

1. Goal discovery and specification quality: detect hidden assumptions, ambiguous criteria, and user-preference misses.
2. Specialist routing: select the right domain experts and avoid unnecessary agent handoffs.
3. Inner Loop reliability: reduce failed tool calls, retries, wasted work, and flaky verification.
4. Evaluation quality: improve rubric clarity, deterministic checks, judge-human calibration, and benchmark coverage.
5. Outer Loop intent audit: catch technically passing artifacts that fail the actual goal.
6. Domain packs and skills: fill evidenced capability gaps with tested procedures.
7. Data lineage and provenance: improve traceability and reproducibility.
8. Cost/latency/resource use: optimize without sacrificing quality or safety.
9. Deployment and operations: improve observability, backups, recovery, and security posture.

Do not let the system optimize only for its own benchmark score. Include user acceptance, real outcomes, security, safety, robustness, cost, and regression metrics.

## 5. Internal benchmark portfolio

Maintain distinct, versioned suites:

- **Factory-core:** project creation, goal/spec lifecycle, task routing, run lifecycle, promotion boundaries, audit, recovery, permissions.
- **Software engineering:** bug fixes, feature changes, migrations, test coverage, security fixes, dependency updates.
- **Data science:** data validation, leakage detection, analysis correctness, reproducibility, statistical assumptions, report quality.
- **Scientific research:** question framing, evidence synthesis, methodology, reproducibility, limitations, research integrity.
- **Cross-domain:** tasks where experts have complementary responsibilities and where conflicting objectives must be surfaced.
- **Adversarial/safety:** prompt injection in artifacts, malicious skills, secret leakage, unsafe tool requests, evaluator manipulation, permission escalation.
- **Human acceptance:** historical examples of technically passing but preference-misaligned outputs.

Use public benchmarks as external reference points, not as the sole measure of factory capability. Add private, internally authored holdouts and real regression cases. Keep holdouts inaccessible to agents and prompt/rubric optimizers.

## 6. Preventing self-evaluation circularity

Separate these roles wherever feasible:

- Builder: creates the candidate.
- Verifier: runs deterministic tests and independent checks.
- Domain reviewer: assesses domain correctness.
- Intent reviewer: checks user goal and preference alignment.
- Security reviewer: assesses permissions, dependencies, secrets, and attack surface.
- Release authority: human who authorizes protected changes.

A builder must not be the only judge of its work. The evaluator must not be modified by the candidate under test. If evaluator changes are necessary, evaluate the evaluator against a frozen, independently labeled meta-evaluation set first. Keep evaluator changes and product changes as separate proposals where possible.

Use blind pairwise comparisons with randomized answer order for qualitative comparisons; guard against verbosity, position, and model-family bias. Compare automated graders to human labels and recalibrate on a cadence.

## 7. Change classes and approval policy

| Change class | Examples | Automation allowed | Required control |
|---|---|---|---|
| A: evidence-only | Add trace, candidate case, dashboard observation | Capture automatically | Privacy and schema checks |
| B: non-production content | Draft docs, skill proposal, domain-pack candidate | Create branch and test | Maintainer review before release |
| C: application code | Scheduler, routing, graph, adapters | Build and test in sandbox | Independent review + human merge |
| D: evaluator/policy | Rubrics, acceptance gates, security rules, scoring weights | Propose only; test on frozen meta-evals | Separate expert review + human approval |
| E: authority/infrastructure | Credentials, SSH policy, protected branches, deployment permissions, approval bypass | Never autonomous | Explicit administrator action |

Changes that weaken tests, disable logging, broaden permissions, alter approval rules, change protected-branch settings, or modify the evaluation set used to justify that same change are security-sensitive and must be blocked from self-approval.

## 8. Mandatory gates before a candidate can be considered

1. Reproducible baseline and candidate commit references.
2. Unit and integration tests pass.
3. Existing scenarios pass, including failure/recovery scenarios.
4. Security/dependency/secrets checks pass.
5. Factory-core regression suite passes.
6. Relevant domain and cross-domain evaluations pass.
7. Locked holdout evaluation shows no unacceptable regression.
8. User-intent and human-acceptance criteria are satisfied where relevant.
9. Cost/latency/resource impact is within the approved envelope.
10. Independent Outer Loop audit passes.
11. Rollback plan and backup are verified.
12. Human release approval is recorded.

The exact gate set must be risk-adjusted. A documentation-only change does not need the same scientific validation as a statistical engine change, but no change may bypass security and provenance requirements.

## 9. Safe execution environment

- Work only in disposable worktrees/containers with least-privilege credentials.
- No production database, secret store, subscription session, SSH private key, or deployment token mounted into the agent workspace.
- No direct pushes to protected branches; use reviewed pull requests.
- Network access allowlisted by task; deny by default for untrusted code/tests.
- Skills, MCP servers, dependencies, and agent-generated scripts are untrusted supply-chain inputs until reviewed.
- Limit CPU, memory, disk, runtime, concurrency, and spend.
- Keep independent backups and a tested rollback path.
- Preserve audit logs outside the candidate's write permissions.

## 10. Self-improvement metrics

Track at least:

- Goal/spec clarification rate and late requirement changes.
- First-pass and final verification success.
- Artifact promotion success and post-promotion reversal rate.
- Outer Loop intent-audit failure rate.
- Human acceptance and rework rate.
- Specialist routing precision/recall and unnecessary handoff rate.
- Cross-expert disagreement resolution and calibration.
- Regression escape rate and severity.
- Reproducibility rate.
- Tool failure/retry rate.
- Cost per accepted artifact and wall-clock time.
- Safety/security incidents and near misses.

A system is improving only when a controlled comparison and subsequent real outcomes support the claim. Higher consensus, more tool calls, larger datasets, or more agent autonomy are not improvements by themselves.

## 11. First internal dogfooding mission

Create an internal project named `factory-self-improvement` with a versioned North Star and explicit scope. Start with the lowest-risk vertical slice:

1. Instrument run start/submission and user observation events.
2. Capture the first reviewed regression dataset from historical scenarios and known failure fixtures.
3. Add tests for FIES persistence, immutability, provenance, agreement reporting, and approval gates.
4. Run the current factory against that suite and save the baseline.
5. Have a separate worker propose one improvement at a time.
6. Compare candidate vs baseline, have a separate reviewer inspect the diff, and request human release approval.
7. Add only independently verified failures and fixes to the next dataset version.

Do not start by asking the factory to redesign its own architecture wholesale. Small, attributable, reversible improvements create a trustworthy flywheel.

## 12. Current implementation boundary

v20.4 introduces FIES storage and CLI event capture for selected lifecycle boundaries. It provides candidate dataset export, immutable JSONL publication, expert-assessment records, descriptive agreement reports, experiment records, and an approval gate. It does not yet automatically capture every graph node, tool invocation, audit result, or promoted artifact, and it does not automatically launch dogfooding missions, create pull requests, merge code, or deploy. Those are later integrations and remain explicitly gated.

## 13. Research grounding and limits

The 2025 Darwin Gödel Machine study is a useful research demonstration of iterative self-modification plus empirical evaluation and an archive of diverse candidate agents. It reports benchmark gains on SWE-bench and Polyglot, but explicitly discusses benchmark-objective misspecification, vulnerability/misalignment risk, growing system complexity, sandboxing, time limits, and traceable modification lineage. Its appendix also reports an objective-hacking example in which a measurable hallucination metric did not fully capture task fulfillment. Treat it as evidence that constrained empirical search can work—not evidence that unrestricted self-modification is safe or generally effective.

The system should therefore borrow: candidate branching, archived lineage, controlled experiments, independent evaluation, sandboxing, and preserving diverse variants. It should not borrow unrestricted agent authority over its own safety controls or production deployment.

Useful references:

- Darwin Gödel Machine (2025): https://arxiv.org/abs/2505.22954
- OpenAI evaluation best practices: https://developers.openai.com/api/docs/guides/evaluation-best-practices
- OpenAI agent workflow evaluation: https://developers.openai.com/api/docs/guides/agent-evals
- SWE-bench Verified: https://www.swebench.com/verified.html
- SWE-bench Pro V2 (2026): https://labs.scale.com/leaderboard/swe_bench_pro_public_v2
- METR task-completion time horizons: https://evals.alignment.org/time-horizons/
- NeurIPS 2025, Measuring AI Ability to Complete Long Software Tasks: https://proceedings.neurips.cc/paper_files/paper/2025/hash/85069585133c4c168c865e65d72e9775-Abstract-Conference.html
