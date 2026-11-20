<div align="center">

# OUTER LOOP

### A governed AI software factory, built around evidence—not autonomous deployment

**Claude Desktop Principal · Git-backed project lifecycle · gated promotion · FIES · bounded learning experiments**

[Explore the interactive dashboard](docs/showcase/index.html) · [Architecture](docs/architecture/README.md) · [Learning system](docs/REAL_PROJECT_LEARNING_SPEC.md) · [Operations](outer_loop/OPERATIONS.md)

> **Current maturity:** factory development and artifact delivery are demonstrated; automatic, independently validated self-improvement is **not yet proven**. This repository is private. The dashboard is a local/offline preview—not a live operations console.

</div>

---

## At a glance

| Area | Evidence-backed status | What that means |
|---|---|---|
| Project lifecycle and Git mirrors | **Implemented** | Project workspace, North Star, immutable backlog, run worktrees, optional Gitea/GitHub mirrors |
| Controlled delivery | **Implemented** | Rails, test/diff sensors, clean-checkout verification, gated promotion |
| Evaluation and provenance | **Implemented, mixed coverage** | FIES records, review records, evaluation graphs; not every delivery executes full run/audit flow |
| Real-project learning receipts | **Deployed in observe mode (reported)** | PRs #83–84 add receipt/decision hooks, replay dedup, and reviewer-only attachment; no production receipts at last report |
| Bounded self-improvement | **Experimental** | Quality graph and Principal evolution compare candidates; experiment orchestration is not automatic |
| Independent FR-001 acceptance | **Not established** | Authenticated reviewer token alone does not prove reviewer separation; offline signing framework/docs exist but live custody needs validation |
| Production playbook self-promotion | **Not authorized** | Human/Principal-controlled gates remain required |

*Historical baseline: master 351b375 (13 Nov 2026). This README has been revised on the proposed 19 Nov feature branch; newly proposed tools remain UNDEPLOYED until the Bridge validates and integrates them. Live-service observations are reported, not independently verified here.*

## Claude Code native /goal Executor delegation (feature-gated candidate)

Versioned Principal North Star/task/manifest/approval/Plannotator goal contracts
can be bound to the existing durable Claude Code Executor. When
`OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1=1`, **every** new delegated task (simple
or complex) requires a concrete measurable completion contract. The worker
uses native headless `claude -p "/goal ..."` with bounded turns, timeout,
existing permissions and **without** bypassing independent factory review.

**Safety:** Goal mode defaults OFF, rejects
`OUTER_LOOP_SANDBOX_DISABLED=1`, and does not prove owner authentication
or native goal evaluator success. It must not be enabled until the
AI-device sandbox and actual CLI support have been independently verified.

See [implementation specification](docs/EXECUTOR_GOAL_DELEGATION_V1.md)
and [Principal/Plannotator template](docs/EXECUTOR_GOAL_PRINCIPAL_TEMPLATE_V1.md).
Offline regression: `python -m pytest -q tests/test_goal_delegation_v1.py`.

---

## PR #110 extension: bounded P0-P2 integration (feature-gated)

Adds standardized internal Executor Lead/Builder/Tester/Internal Reviewer role
instructions, a **read-only** FIES-to-playbook experiment proposal projection,
and a bounded read-only operations snapshot MCP. These extend the existing
factory architecture rather than introducing another scheduler, agent host,
dashboard service, or learning loop.

The new MCP tools are `real_project_learning_playbook_proposals` and
`factory_operations_snapshot_v1`. Neither launches Claude, writes playbooks,
approves reviews, controls workers, or proves a live agent session. Existing
performance dashboards stay static/read-only, and native goal activation
remains OFF until verified sandbox and owner approval.

See [P0-P2 integration specification](docs/FACTORY_GOAL_P0_P2_EXTENSION_V1.md).
Offline tests: `python -m pytest -q tests/test_factory_integrated_p0_p2_v1.py`.

---

## RAIB benchmark candidate (separate draft PR)

A staged, **synthetic-only** RAIB benchmark now measures graded lexical
retrieval (nDCG@3, Recall@3, MRR@3, precision), missing-category detection,
CAS/preview-provenance integrity, ingestion throughput and observable latency.
Human relevance judgments, native Vega fidelity and Plannotator GUI
verification require separate trusted evidence; offline PASS cannot promote
a reference or establish production quality.

Run from an **isolated staging checkout** after validating the independent
factory smoke PR #106:

    python -m pytest -q tests/test_raib_benchmark.py tests/test_raib_visual_benchmark.py tests/test_raib_judged_eval.py
    python -m outer_loop.raib_benchmark

Documentation: [RAIB benchmark specification](docs/RAIB_BENCHMARK_SPEC_V1.md)
and [Bridge runbook](docs/RAIB_BENCHMARK_BRIDGE_RUNBOOK_V1.md).

**Candidate only:** no benchmark deployment or live data mutation is implied.

## Factory lifecycle smoke and role contracts (candidate)

A reusable **isolated offline smoke suite** exercises representative Principal,
role-gate, North Star, playbook, Git run worktree, simulated Executor/Reviewer,
RAIB CAS, evidence, queue and FIES paths, then emits an honest JSON/Markdown
coverage report. It never uses Claude or live Plannotator and does not mutate
production state.

Run from an isolated checkout:

    python -m outer_loop.factory_smoke_runner

Review:
- [Factory role and lifecycle specification](docs/FACTORY_ROLE_AND_LIFECYCLE_SPEC_V1.md)
- [Test matrix and research](docs/FACTORY_SMOKE_TEST_PLAN_V1.md)
- [Bridge integration runbook](docs/FACTORY_SMOKE_BRIDGE_RUNBOOK_V1.md)

A passing offline smoke is **NOT** independent review, authenticated owner
approval, successful real GUI rendering or a production E2E verdict.
The positive trusted Executor lifecycle handoff remains disabled pending
actual approval/test attestation. This feature-branch suite itself is
not deployed merely because it appears in the README.

---

## Current vNext operating model (19 November 2026)

This README covers the **existing Outer Loop factory** and the more recent
native Claude Code Executor/RAIB implementation. Treat live production status
as **reported evidence** unless independently checked on the Ubuntu device.

- **Claude Desktop Principal** owns project intake, North Star, backlog,
  task specifications, playbook choice, versioned manifests and owner gates.
  Prefer **Outer Loop MCP**; AI-device-shell is a diagnostic/deployment
  exception. See [Principal operating contract](docs/PRINCIPAL_OPERATING_CONTRACT_VNEXT.md).
- **Outer Loop MCP and graph** own run_start, run_resume, evaluation interrupts,
  FIES recordkeeping and guarded promotion. They are not interchangeable with
  a general-purpose shell or a standalone executor job.
- **Plannotator** is one project thread for decisions, reference previews,
  approval, durable job receipts and evaluation evidence; it is not the CAS.
- **Executor vNext** is an opt-in headless Claude Code job under the aipc
  account with a durable queue, bounded session, self-repair and hashed
  evidence. Self-reported PASS is not an independently validated test gate.
- **RAIB v3 + package vNext** use SHA256 content-addressed original assets,
  package/member provenance, reviewed quality status, derivative records and
  FTS5 indexing. Pending and exploratory sources do not become approved
  exemplars automatically. Native Pillow/FFmpeg/Blender preview processing
  was exercised in deployment canaries.
- **Proposed upgrade on this branch:** discoverable Principal tool contract,
  cross-index multi-category retrieval, verified Plannotator evidence packs,
  source-extraction receipts and an opt-in gated Executor-to-run handoff.
  These are code candidates **not deployed** simply by opening a PR.

### Factory lifecycle and real completion boundaries

Project/intake -> North Star -> backlog/task spec -> review references and
playbooks -> run_start (real factory run-N worktree) -> explicit owner approval
-> executor_vnext_enqueue -> evidence capture and tests -> validated
executor_vnext_lifecycle_handoff / run_resume -> evaluation interrupts and
independent review if required -> authorized Git integration -> FIES and
completion records.

The lifecycle handoff requires actual test-gate and owner-approval references,
a pinned commit and verified raw evidence; it does **not** autonomously
accept a Claude self-PASS, merge, deploy or promote RAIB.

The production Bridge previously reported native Executor canaries and real
RAIB previews on commit 1e8350dee16e52f1912cdfbbf6a242e08c6f5186;
this is not an independent confirmation of current services. The paused
ultra-example-proj must not be dispatched until its owner approval and
relevant prerequisites are satisfied.

See the [19 November system audit and gaps](docs/FACTORY_VNEXT_SYSTEM_AUDIT_2026-11-19.md)
and the [vNext implementation notes](docs/VNEXT_EXECUTOR_RAIB_IMPLEMENTATION.md).
The original vNext implementation notes were written for PR #99 and are
historical development instructions; Bridge production receipts supersede
their initial staging-only warning.

---

## The architecture

```mermaid
flowchart LR
    O[Human owner] -->|Goals & approval| P[Claude Desktop Principal]
    P -->|MCP / SSH boundary| F[Outer Loop on Ubuntu AI device]
    P -->|Isolated coding session| B[Inner Loop Builder]
    F --> N[North Star + immutable backlog]
    N --> R[Factory run / worktree]
    B -->|Git branch + artifacts| G[(Private GitHub mirror)]
    G --> X[Promotion gate: rails / sensors / make test]
    R --> X
    X --> E[FIES receipts / review evidence]
    E --> Q{Learning eligibility}
    Q -->|Not eligible| Z[Record / monitor]
    Q -->|Candidate, approved budget| C[Isolated playbook comparison]
    C --> A[Independent assessment + owner decision]
    A -.->|Explicitly authorized| P
```

The Principal controls orchestration. The factory controls project state, admission rules and evidence. Neither learning eligibility nor a passing test is permission to launch an experiment, merge code, or deploy a playbook.

## How a project moves through the factory

1. **Register:** `init_project` creates `workspace/<project-id>/` and its seed Git history. North Star and backlog tasks are written through the factory interface.
2. **Develop:** either the normal `run_start` → paused Inner Loop → `run_resume` path, or an authorized factory-mirrored GitHub development branch.
3. **Verify:** the guarded `promote_from_github` path performs diff sensors, protected-path checks and real clean-checkout `make test` verification. A passing gate is not an independent product audit.
4. **Observe:** in `observe`, milestone receipts and deterministic eligibility decisions can be recorded in FIES. `disabled` remains inert; the feature is not a self-improvement runner.
5. **Learn, when justified:** only authenticated, grounded findings and a trusted positive budget can make a verified milestone `candidate_eligible`. The existing quality graph and experimental playbook registry require separate orchestration and review.

```mermaid
stateDiagram-v2
    [*] --> Registered
    Registered --> BacklogReady: North Star and task specification
    BacklogReady --> Development: Authorized inner-loop work
    Development --> Verified: Test and promotion gate passes
    Development --> Escalated: Gate or criteria fail
    Verified --> Observed: Learning mode observe/enabled
    Observed --> NotEligible: No grounded gap or zero budget
    Observed --> AwaitingReview: Unattributed gap
    Observed --> CandidateEligible: Authenticated finding + trusted budget
    CandidateEligible --> ExperimentalComparison: Separate authority required
    ExperimentalComparison --> OwnerReview
    OwnerReview --> [*]
    NotEligible --> [*]
    Escalated --> [*]
```

## Core components

| Module | Responsibility |
|---|---|
| [`outer_loop/graph.py`](outer_loop/graph.py), [`backlog_graph.py`](outer_loop/backlog_graph.py) | Run and task-spec lifecycle with explicit handoffs |
| [`outer_loop/git_ops.py`](outer_loop/git_ops.py), [`github_mirror.py`](outer_loop/github_mirror.py) | Workspace history, worktrees and mirrors |
| [`outer_loop/rails.py`](outer_loop/rails.py), [`promoter.py`](outer_loop/promoter.py) | Admission, safety and delivery verification |
| [`outer_loop/intelligence/store.py`](outer_loop/intelligence/store.py) | FIES evidence, dataset and experimental records |
| [`outer_loop/learning_evidence.py`](outer_loop/learning_evidence.py) | Real-project receipts, stable replay, eligibility policy |
| [`outer_loop/quality_graph.py`](outer_loop/quality_graph.py) | Bounded artifact comparison with caller-supplied evaluator/Builder results |
| [`outer_loop/intelligence/principal_evolution.py`](outer_loop/intelligence/principal_evolution.py) | Isolated experimental playbook comparisons |
| [`outer_loop/mcp_server.py`](outer_loop/mcp_server.py) | Scoped Principal/reviewer tool interface |

## Demonstration projects and evidence

### PrivasiSiap — REAL-002

A private, local-first Indonesian PDP preparation prototype: questionnaire, readiness checklist, processing inventory, incident log, request tracking and legal-source viewer. Delivered through the factory-managed GitHub promotion route.

- [Private product repository](https://github.com/hendragon4637/pdp-readiness-toolkit) (requires access)
- Promoted product commit reported and independently checked: `d9bbbe9987ec7d2c1d09c65824d5011da2a627ba`
- Reported tests: **56 unit passes**, **22 browser E2E passes**; uploaded evidence HTML still contained an earlier **20/20** count and needs reconciliation.
- Product code and UI have been demonstrated. An FR-001 independent review and measured generalized self-improvement have **not** been demonstrated.
- Unverified `PP 33/2026` legal claims remain UNKNOWN. The prototype is not legal advice.

### Experiment readiness — PDP-EXP-001

A preregistered, bounded test-generation/playbook comparison using seeded mutants and hidden holdouts was **prepared but not launched** in the last owner-facing report. It must not be presented as an observed performance gain.

### Business Simulation Lab

The repo contains business-simulation and quality modules, with earlier reported BIZ-001/BIZ-002 trials **inconclusive/failed**. They are research evidence, not customer or revenue validation.

## Explore the evidence dashboard

**[Open the standalone HTML dashboard](docs/showcase/index.html)** — works offline in a browser and includes a component explorer, lifecycle map, milestones, evidence confidence filters, a project case study and future-release readiness. It is a **curated snapshot**, not an authenticated live feed. In GitHub, select *Download raw* and open locally; GitHub's code viewer will not execute HTML scripts.

The dashboard deliberately has no telemetry, CDN, remote data fetches, storage writes or publishing workflow. It can be reviewed privately before any future publishing decision.

## Local development / operating safely

- Start with [`outer_loop/OPERATIONS.md`](outer_loop/OPERATIONS.md) and the deployment guides, but **check their vintage**: some older documents and `.env.example` retain references to retired OpenCode/Promptfoo pathways.
- The active deployment must use the current secure Principal and MCP paths. Do **not** treat historical OpenCode/Promptfoo examples as executable guidance.
- Python dependencies and project-specific procedures live in [`pyproject.toml`](pyproject.toml), [`outer_loop/requirements.txt`](outer_loop/requirements.txt), and [`outer_loop/desktop_projects/`](outer_loop/desktop_projects/).
- Avoid sourcing `.env.example` unchanged: it includes historical placeholders and incompatible defaults. Never commit `.env`, tokens or signed credentials.
- A real project typically exposes `Makefile` targets such as `run`, `ready`, `test`, and `stop`. Verify each project's own contract before invoking it.
- **Operational constraints in the reported deployment:** no swap, no local LLM inference, no OpenCode/Promptfoo, separate human and AI-device roles.

## Security and authority boundaries

- Explicit owner approval for production-affecting actions, experiment launch and playbook promotion.
- Strict MCP authentication for reviewer-only findings attachment; **token possession is not independent reviewer custody**.
- Negative findings must reference actual evidence. Do not forge receipts, rewrite historical FIES or loosen frozen acceptance criteria.
- Keep the dashboard unpublished by default. GitHub Pages publishing may expose content depending on account and Pages visibility settings.

## Roadmap

| Track | State | Next proof needed |
|---|---|---|
| Private project delivery and gated promotion | Demonstrated | Repeat across multiple projects |
| Real-project FIES evidence (PR #83/#84) | Deployed, observed in isolated probes | Real production milestone receipt in `observe` |
| Authenticated negative-finding flow | Implemented and isolated-tested | Reviewer custody and live proof |
| PDP-EXP-001 test strategy comparison | Preregistered | Execute frozen replicated control/candidate experiment |
| Independent FR-001 assurance | Incomplete | Owner-held external signing and audit validation |
| Factory-level self-improvement | **Not proven** | Independent repeatable cross-task gains without regression |

## Documentation index

- [Architecture and contracts](docs/architecture/README.md)
- [Learning eligibility specification](docs/REAL_PROJECT_LEARNING_SPEC.md)
- [Corrective integration and known limits](docs/REAL_PROJECT_LEARNING_CORRECTIVE.md)
- [FR-001 independent-review design](docs/FR-001_frozen_review.md)
- [Factory dogfooding model](outer_loop/DOGFOODING_SELF_IMPROVEMENT.md)
- [Interactive local dashboard](docs/showcase/index.html)
- [Showcase data provenance and publication checklist](docs/showcase/README.md)

---

<sub>Documentation updated on feature branch · 2026-11-19 · private repo · not a production deployment receipt.</sub>