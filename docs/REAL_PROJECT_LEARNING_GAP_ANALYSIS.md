# Real-project learning gap analysis

## Scope and finding

The repository already has the experimental machinery needed for bounded
factory learning. The missing integration was a durable, replay-safe adapter
from an authoritative product-delivery outcome to deterministic learning
eligibility. This change therefore adds no scheduler, agent runner, model call,
or playbook promotion path.

## Existing paths inspected

### Full run lifecycle

- `outer_loop.graph.start_run` admits a run through `rails.admit_run_start`,
  creates the worktree, pins runtime mode, and pauses at `await_inner_loop`.
- `resume_run`, `resume_evaluation_plan`, and `resume_external_review` preserve
  separate typed interrupt boundaries. The Python backend does not impersonate
  Builder, Evaluator, or Auditor agents.
- `outer_loop.nodes.promote` calls `git_ops.promote_run` only after the frozen
  evaluation gate passes. `nodes.escalate` is the terminal non-promotion path.
- Strict external-review evidence is already written to FIES as
  `outer_loop.external_review_completed`. Authentication occurs in
  `mcp_server.run_submit_external_review`; a caller-supplied actor label alone
  is not proof of independence.

This PR records the learning receipt after `promote_run` returns, and records a
failed/unknown terminal receipt on escalation. The run/thread identity remains
`<project>/run-<N>`; no run is invented for a direct promotion.

### Direct gated GitHub promotion

- `mcp_server.promote_from_github` delegates to `promoter.promote` when the
  Level 7 gate is enabled.
- `promoter.promote` already owns PAUSE/lock/breaker admission, candidate SHA
  pinning, protected-diff sensors, clean-worktree `make test`, compare-and-swap,
  and promotion logging.
- A successful REAL-002-like direct promotion is therefore authoritative
  product-delivery evidence, but it is not an independent factory-learning
  evaluation.

This PR records a receipt only after the gated verification result is known.
Rejected attempts with a pinned candidate are recorded as failures. If the
legacy gate is explicitly disabled, the merge remains supported but its
receipt says `verification=not_run`; it cannot become eligible.

## Existing facilities reused

- `intelligence.store.FIESStore`: SQLite/WAL durable evidence and immutable
  records. Two additive tables are used rather than a second database.
- `quality_graph`: bounded interrupt/resume baseline, critique, candidate and
  comparison contract. It still executes no agent itself.
- `intelligence.principal_evolution`: content-addressed experimental playbooks,
  paired comparisons, frozen evidence, and separate approval state.
- `mcp_roles.authorize_tool`: existing per-tool HTTP role boundary. The added
  candidate query is read-only and may be used by the reviewer role.
- Existing product-promotion and frozen-review gates are unchanged.

## Gap closed

`outer_loop.learning_evidence` now provides:

1. immutable milestone receipts pinned to source kind/ID and Git SHAs;
2. replay-stable receipt and decision keys with conflict detection;
3. trusted, code-owned eligibility policy and policy hash;
4. explicit `not_eligible`, `candidate_eligible`, `escalate`, and
   `awaiting_independent_review` states;
5. allowlisted reference-only evidence fields with basic secret screening;
6. stable, paginated, read-only MCP inspection;
7. handoff references to existing experimental machinery with
   `launch_authorized=false` and no production-playbook authority.

## Intentionally not coupled

- Product promotion does not wait for the learning store. A store failure is
  visible as `recording_failed` and is retryable, but never rolls back or
  downgrades product delivery.
- A clean success is `not_eligible`; passing tests are not a learning defect.
- Eligibility never launches `quality_graph`, creates an experimental
  playbook, changes a scheduler, or activates a production playbook.
- Internal/self review remains pending or not run. Only the authenticated MCP
  reviewer boundary can attach server-authenticated reviewer identity.
- Missing screenshots are not failure for non-UI work; missing evidence is an
  empty reference list or explicit `not_run`/`unknown` state.

## Live deployment risk

The feature defaults to `disabled`, so existing promotion and run semantics are
unchanged. `observe` writes receipts and decisions but never authorizes work.
`enabled` changes candidate classification only; it still does not launch an
experiment. The schema migration is additive (`CREATE TABLE IF NOT EXISTS`).
