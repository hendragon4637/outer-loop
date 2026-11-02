# Goal convergence and heterogeneous domain architecture

## Non-negotiable execution boundary

The Inner Loop continues to own plan → build → verify → repair → repeat → automatic promotion. Outer Loop audits the exact promoted artifact/commit SHA independently. The goal/specification convergence process happens **before** execution; it must not become a second promotion gate or silently change Inner Loop promotion semantics.

## Goal record

`outer_loop.goals.models` introduces versioned primitives for:

- North Star intent;
- requirements and acceptance criteria;
- quality dimensions with positive/negative examples and trade-offs;
- assumptions with confidence, impact and validation plan;
- uncertainties with severity and resolution route;
- user decisions, evidence and preference examples.

`assess_convergence()` is deterministic and explainable. Critical open uncertainty and requirements without acceptance criteria block readiness. Other gaps remain visible warnings. Readiness is not a promise that a subjective preference has been fully captured; the independent intent audit remains necessary.

## Two complementary discovery modes

1. **Interactive discovery:** the accountable Principal asks the user high-value questions, elicits comparisons/examples, records decisions and versions the specification.
2. **Autonomous refinement:** specialists research standards, inspect references, identify contradictions, generate reversible prototypes and prepare unresolved decisions while the user is away.

Both modes update the same versioned Goal record. No competing prompt or chat transcript is the source of truth.

## Human decision policy

- Researchable facts and standards: investigate autonomously with evidence.
- Low-risk, reversible technical assumptions: propose, document and revisit.
- Reversible alternatives: prototype and compare.
- Subjective preferences: elicit from the user with examples and comparisons.
- Major scope/strategy trade-offs, safety/legal/ethical questions: escalate.

## Principal and domain registry direction

Keep separate concepts separate: domain, Principal, specialist, capability, model, runtime, application, skill, tool and evaluator. A major deliverable has one accountable Principal and may have multiple specialists. A domain catalogue entry does not imply that a complete production pack exists.

`registries/domain_catalog.json` records all requested initial domains and explicitly labels maturity. Software engineering, UX, data science and scientific research are pilot packs; other packs are starter or experimental until their workflows, integrations and benchmarks are validated. `principal_registry.example.json` is a seed, not a production identity/permissions database.

## Current implementation status

This update adds the goal data model, readiness assessment, domain catalogue and Principal seed registry. It does **not** yet wire interactive/autonomous discovery into a persistent LangGraph checkpointed workflow, add a durable registry database/API, or deliver mature specialist evaluators for every domain. Those are the next implementation milestones; do not describe the architecture as fully operational until their tests and live integrations pass.
