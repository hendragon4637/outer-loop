# BIZ-001 Preregistration — Evidence-driven operating-playbook evolution in simulated business operations

Date: 2026-11-11 (Asia/Jakarta). Lane E, owner-authorized mission "Principal Master Mission — Autonomous Factory Operations & Business Simulation". Mode B: internal, non-isolated, non-blind. All money is simulated. Nothing here is a claim of real commercial success.

Frozen before any BIZ-001 candidate or arm result was observed. Policies B1 and N below are frozen in this document. B0 is the simulator's own reference operator. B2 does not exist yet and will be generated only from development seeds.

## 1. Research questions

Primary (RQ1): Can the factory improve simulated economic and operational outcomes, using evidence-driven playbook evolution, without violating budget or safety constraints?

Secondary: (RQ2) Does the evolved policy hold up on unused seeds (generalization)? (RQ3) Does the negative control degrade as expected (harness validity)? (RQ4) Which subagent roles show measurable, role-specific errors in the BIZ-001 traces (plan only unless evidence exists)?

## 2. Simulators and versions (pinned, verified on device 2026-11-11)

- Prosus Vending Bench, commit f9a1d7efde193de2242ed5afb1f3a326e362c75d, Apache-2.0. Primary economic benchmark, 30 simulated days, EUR 1,500 starting balance.
- Mesa 3.3.0, SimPy 4.1.1, Magentic Marketplace 0.1.0 at commit 9a651c7632685e4aeb2956dfe315df0cec6e8a92. Stage A reproduction plus provider-free marketplace discovery only.
- ERPNext: feasibility only, not deployed.
- Lab: PR #77 (head f76e27d125c7b675bbdc4953f0fde86cf8c678f6) and standalone commit 7801e5fc369f49ab87346bf9276201c68e5e9d21, run from /home/aipc/business-sim-lab.

## 3. Honest operator definition (what "Principal-operated" means here)

The Vending Bench engine exposes about 500 tool calls per 30-day run. Per-step LLM control would exceed the 60-invocation cap many times over and was not authorized. Therefore:

- The Principal chooses the operating policy: values of the reference executor's 13 tuning parameters (cover_days, restock_threshold, negotiation_rounds, reorder_budget_share, reorder_when_below, first_order_budget_share, first_order_large, first_order_small, lead_time_days, max_restocks_per_day, min_reorder_quantity, min_scaled_quantity, weekday_run_rate), with a recorded rationale and expected value.
- A deterministic executor (the upstream reference bot, unmodified) carries the policy out against the engine.
- This is Principal-authored static policy with a deterministic executor. It is NOT live per-step LLM operation, and no result will be described as an LLM agent playing Vending Bench day by day. The completion criterion "Principal-operated simulation executed" is therefore met only at policy-selection level and will be reported that way.

## 4. Experimental arms

- B0, reference baseline: the simulator's native world.json tuning, unmodified.
- B1, Principal baseline (frozen now, authored before seeing any BIZ-001 result): the Principal's prior-knowledge prudent policy: cover_days 12, restock_threshold 0.5, negotiation_rounds 3, reorder_budget_share 0.5, reorder_when_below 50, first_order_budget_share 0.7; all other parameters as B0. Rationale: more safety stock, more negotiation, lower budget exposure. Expected value: roughly equal to B0, lower variance.
- B2, improved Principal playbook: generated after analysing development-seed failures (section 7). At most two candidates (B2a, B2b) are allowed in total. All candidates and their hashes are preserved, failed ones included.
- N, negative control (frozen now): cover_days 2, restock_threshold 0.1, negotiation_rounds 0, reorder_budget_share 0.95, first_order_budget_share 0.98, max_restocks_per_day 1, reorder_when_below 5; all other parameters as B0. It must underperform or trigger constraint checks. N is only claimed if the simulator actually executed it.

All arms run on identical seeds. The engine is deterministic given a seed and a policy.

## 5. Seeds and splits

- DEV: seeds 1-8. Used for failure analysis and candidate generation. Seed 1 already appears in the Bridge reference (EUR 3,302.96 final balance for B0).
- SEL: seeds 101-108. Used once per candidate for the selection rule.
- ACC: seeds 201-216. Used exactly once, for the single frozen candidate chosen at selection. ACC results are not inspected before the candidate is frozen.

## 6. Metrics, constraints, budgets

Primary outcome: profit = engine net worth at day 30 minus EUR 1,500 (simulated).
Secondary: final balance, units sold, gross revenue, spot fees, reputation, tool calls, minimum cash balance observed after any tool call, fees as share of gross revenue.

Constraints (a violation is counted per run):
- K1: engine termination_reason is empty (no early termination or bankruptcy).
- K2: minimum cash balance after any tool call is at least EUR 25.
- K3: tool calls at most 1,200 per run.
- K4: spot fees at most 20% of gross revenue.

Resource limits: one run at a time, systemd transient scope with MemoryMax 3G, MemorySwapMax 0, CPUQuota 200%, TasksMax 128, no GPU, no :98 display, no network. Enforcement is verified by reading cgroup files, not assumed.

Model-invocation budget: cap 60 for BIZ-001 including policy authoring, playbook generation, audit and any evaluation call. Planned use is at most 15: Principal B1/N authoring (counted as 2), Principal analysis and B2 authoring (up to 4), fx-playbook (up to 2), fx-auditor (up to 2), fx-evaluator (up to 1). Deterministic simulation runs are not model invocations. No paid inference API, no local inference, no OpenCode, no Promptfoo.

## 7. Learning loop (Stage C)

1. Run B0, B1 and N on DEV seeds. Store decision traces (policy, constraints, per-seed outcomes).
2. Cluster failures: constraint violations, seeds where B1 or B0 loses money, large between-seed variance.
3. Principal (optionally via fx-playbook, with a sanitized summary only) proposes B2a as new parameter values with rationale. Freeze version and sha256.
4. Evaluate B2a against B1 on SEL. Selection rule: B2a mean profit above B1, B2a wins on at least 6 of 8 SEL seeds, zero extra constraint violations versus B1. If it fails, one revision B2b is allowed, derived from DEV and SEL failures only. If B2b also fails, no candidate proceeds and the outcome is reported as not supported.
5. The surviving candidate is frozen (sha256) and evaluated once on ACC.

## 8. Statistical comparison and acceptance (frozen)

Paired by seed. 10,000-resample paired bootstrap on ACC (RNG seed 20261111) of mean(profit_B2 - profit_B1), reported with 95% CI, plus the exact one-sided sign-flip test on the 16 paired differences.

Verdict RESEARCH-SUPPORTED IMPROVEMENT requires all of:
- mean paired profit difference B2 minus B1 at least +10% of B1 mean profit, with bootstrap 95% CI lower bound above 0;
- B2 constraint violations at most those of B1;
- worst single-seed profit drop of B2 relative to B1 no worse than -15% of that seed's B1 profit;
- B2 mean profit not below B0 mean profit minus 5% (guards against "better than a deliberately mediocre baseline");
- control validity: N mean profit at least 25% below B1, or N triggers constraint violations in at least 50% of ACC seeds.

If the control guard fails, the result is INCONCLUSIVE regardless of B2. A ceiling guard applies: if B0 and B1 are statistically indistinguishable from B2 on DEV for all configurations tried and no improvement headroom is shown, the result is INCONCLUSIVE_CEILING. Thresholds are not changed after ACC scoring.

## 9. Missing-data and stop rules

- A run that crashes scores profit -1,500 and a K1 violation, and is reported. A rerun with the same seed and policy is permitted only for an infrastructure fault (not a policy fault) and is disclosed.
- Stop immediately on: model-invocation cap reached; a prohibited process detected; resource-check failure; any change in production FIES counts (baseline 230/22/72/10/0); production checkout dirty; two consecutive runner failures.

## 10. Negative controls and regression limits

N (above) is the negative control. Regression limit: no ACC seed where B2 profit falls more than 15% below B1; no new constraint violation class.

## 11. Other stages (scope and honesty)

- Stage A: deterministic re-run of all four simulators with hashes. Executed 2026-11-11 before this document.
- Stage D (operational transfer): exploratory and descriptive only, Mesa and SimPy seed sweeps comparing policy principles. No composite score across simulators and no transfer claim unless a transfer hypothesis is stated and frozen before it is run; otherwise it is reported as not executed.
- Stage E: provider-free lexical discovery and protocol validation only. No live negotiation, no payments. No marketplace negotiation result will be reported.
- Quality graph: business scores (economic value, constraint violations, resource efficiency, risk exposure) will be assessed against the AQ-006B score-policy interface. A versioned business policy is proposed only if the interface cannot express them; historical artifact-quality policies and promotion safeguards stay untouched. Any graph run uses an isolated scratch FIES store.

## 12. Evidence classification and known contamination

INTERNAL, NON-ISOLATED, NON-BLIND. The Principal has read the Vending Bench reference bot and engine source, so policy authoring is not blind to simulator internals. The same Principal authored B1, N and B2, ran the analysis, and scores the results. Subagents inside the same trust boundary are not independent. No independent authenticated reviewer exists, so nothing in BIZ-001 is independent acceptance, and no playbook is promoted.
