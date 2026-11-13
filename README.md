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

*Code basis: `master` at `351b375d6d29aaa8e15d362b5661fb26590aabbc` (13 Nov 2026). Live-service observations are separately reported, not independently collected by this documentation.*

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

<sub>Documentation snapshot · 2026-11-13 · source master `351b375` · private repo · no publish / no deployment triggered by this document.</sub>