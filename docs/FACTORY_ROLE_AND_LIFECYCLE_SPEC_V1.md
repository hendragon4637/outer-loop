# Factory roles and lifecycle specification v1

This document is a design/test specification, not access-control middleware.
The runtime source of truth remains mcp_roles.py, runtime_guardrails.py,
graph.py, executor_vnext.py, executor_lifecycle_vnext.py and RAIB modules.
Versioned machine-readable actor mapping lives in
outer_loop/registries/factory_role_scope_v1.json.

## 1. Separation of responsibility and authority

| Role | Scope | Authority boundary |
|---|---|---|
| Human owner | Manifest approval, source rights, quality promotions and deployment exceptions | Human approval is not an independent technical audit |
| Claude Desktop Principal | MCP-first project, North Star, backlog, playbooks, RAIB selection, thread, run_start/delegation | Client coordination role, NOT intrinsically an HTTP builder or reviewer token |
| Executor Lead | Bounded Claude Code in a factory worktree | No merge, deployment, RAIB quality promotion or independent acceptance |
| Builder | Scoped worktree implementation and submission | Strict MCP factory-builder for protected submission |
| Tester | Deterministic checks, evidence and commit hash | Responsibility, not currently a dedicated MCP token scope |
| Internal Reviewer | Diagnose and repair within Executor loop | Not independent reviewer |
| External Reviewer | Frozen criteria against pinned commit | Strict MCP factory-reviewer, cannot be a builder |
| RAIB curator | Source licensing, CAS, derivatives and preview evidence | Human review required for quality promotion |
| Factory gate | Enforce roles, guard mode, graph stages, rails | Server checks, not a conversational role |
| FIES/REA observer | Track verified receipts and learning eligibility | No autonomous experimental inference or promotion |
| ChatGPT Bridge | Isolated development, tests and authorized source deployment | Temporary integrator, not Principal or independent reviewer |

Role labels and session-ID strings are not credential identity or evidence
that a genuine external reviewer was independent. Avoid inventing a
factory-tester scope or using the Executor internal reviewer as external review.

## 2. Whole lifecycle scope and state transitions

| Stage | Authority | Actual tools/component | Gate and proof |
|---|---|---|---|
| Orient | Principal | list_projects, backlog_list, run_status, principal_operating_contract_vnext | Reuse existing IDs and states |
| Project intake | Principal/owner | init_project, northstar_edit, draft_start, backlog tools | Real project and task spec, not only Markdown |
| Playbook | Principal/owner | playbook_activation_propose, approve, record_invocation | Version-bound activation; mismatch blocks admission |
| RAIB | RAIB curator/Principal | reference_search_vnext_multi, reference_package_vnext_extract, reference_evidence_vnext_publish | All requested categories; source, license, preview and review state |
| Manifest | Human owner | Exact versioned Plannotator manifest and explicit approval | No executable dispatch before approval |
| Prepare | Factory | run_start, graph checkpoint, run_status | Actual run-N worktree and frozen criteria |
| Delegate | Principal | executor_vnext_enqueue, durable jobstore | One authorized idempotent dispatch |
| Inner loop | Executor/Builder/Tester/Internal Reviewer | Bounded Claude Code, test commands and EvidenceRun | Real pinned commit, tests and source-linked evidence |
| Handoff | Builder/factory | executor_vnext_lifecycle_status/handoff, run_resume | Trusted test/approval proof required, flag OFF until proven |
| Evaluate | Independent Reviewer/factory | run_submit_external_review and evaluation-plan tools | Distinct scope, frozen commit and criteria |
| Git | Principal + guarded integration | promote_from_github or authorized Git PR process | Required checks and deployment authorization |
| Learn | FIES/REA/Principal | learning_evidence, FIES receipts | Observe mode is not autonomous self-improvement |

The above is the intended workflow, not a claim that one unattended controller
currently advances all stages.

## 3. Invariants and failure behavior

- Task/run/job/commit identity must stay bound through evidence and review.
- Wrong graph interrupt and stale commit fail closed.
- Builder and external reviewer credentials cannot be the same.
- A reviewer failure escalates; it cannot become an implicit promotion.
- Durable job queue is fenced and idempotent; no double dispatch.
- RAIB original CAS remains intact; successful previews never auto-approve.
- Plannotator read-back proves publication, not GUI rendering.
- FIES learning eligibility is not proof of independently verified improvement.
- Git approvals for source are not owner approvals of the project manifest.
- No production project, real credentials, paid Claude, service restart or
  unrestricted shell operation in an offline smoke test.

## 4. Scoped role prompt contracts

Principal: "Use Outer Loop MCP first. Establish project and task records.
Present category-complete authentic RAIB evidence and a versioned manifest.
Wait for explicit owner approval, bind a factory run-N, delegate one bounded
Executor job, and coordinate review without bypassing gates."

Executor Lead: "Work only in the approved run-N worktree. Coordinate Builder,
Tester and internal Reviewer. Report evidence files, pinned commit, genuine
tests and blockers. Never merge, deploy, promote RAIB or claim independence."

Builder: "Implement scoped task, test it, commit, and submit a pinned SHA with
genuine evidence. Never create your own independent reviewer receipt."

Tester: "Test the frozen commit reproducibly; record commands, outputs, counts,
logs and hashes. Label simulated checks as simulated."

Internal Reviewer: "Review implementation defects for repair, without
claiming external independent quality acceptance."

External Reviewer: "Check independently accessible evidence against each
frozen acceptance criterion. Use reviewer-only authenticated scope; never
write source or impersonate the builder."

RAIB Curator: "Check rights, original/member hashes, extraction provenance,
real image derivatives and pending quality states. Require actual human
quality review for promotion."

Bridge Integrator: "Test in disposable isolated directories first. Deliver
code, tests and reports. Apply authorized source deployment only after gates.
Preserve paused projects, production CAS and disabled lifecycle handoff."

## 5. What this suite proves vs does not

REAL IN TEST ISOLATION: git init/commits/promotion in tmp_path, LangGraph
SQLite checkpoints and interrupts, FIES observe-mode records, jobstore lease
fencing, worker result recording, EvidenceRun hashes, RAIB ZIP CAS/extraction
and multi-intent search, and actual runtime guard functions.

TEST DOUBLES: Claude Code output, Plannotator transport, independent reviewer
receipt, approval provenance and Ubuntu sandbox invocation. They are never
represented as live client proof.

NOT COVERED: real Claude Desktop tool discovery, true owner approval
authentication, independently attested positive vNext handoff, actual GUI,
native Blender/Vega/video fidelity, production bwrap and zero swap, GitHub
branch protections or live E2E learning and self-improvement.

The existing lifecycle handoff is deliberately disabled until trusted approval
and test evidence are validated; this PR does not enable it.
