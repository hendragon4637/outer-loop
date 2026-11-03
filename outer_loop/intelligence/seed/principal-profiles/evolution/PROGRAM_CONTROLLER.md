# Research program controller (PR #34)

Code: `outer_loop/intelligence/principal_program.py` (controller, ledger, CLI) and `principal_program_evidence.py` (read-only adapter). Tests: `tests/test_principal_program.py`. Walkthrough: `python3 -m tests.program_demo`.
Interface with PR #33: `EVIDENCE_QUALITY_CONTRACT.md` (this directory). The overlay is `principal_evidence_quality.effective()` from PR #33; the controller degrades to "nothing assessed" if it is absent.

The controller sits above the bounded generation loop (`principal_continuation`, `principal_experiment`). It plans, gates and records campaigns. It runs no generation, calls no model and no network, and writes only under its own state directory. Generation records are read, never written.

## Model

- **Campaign:** a bounded run of generations in one domain lane. One campaign per lane at a time. The imported gen-002..005 run is `camp-001`.
- **Ledger:** `<state-dir>/ledger.jsonl`, append only, hash-chained (`seq`, `prev`, `sha256`). Controller state is always a replay of the ledger. A broken line, hash or sequence raises `LedgerCorrupt` and the controller stops. Bytes after the last newline are a torn write: ignored, then discarded at the next append. Appends are serialized by a file lock. Each entry is also written to FIES as `principal_program.transition` when a store is given.
- **Charter:** the campaign's objective, budget, basis (evidence it relied on, with assessment hashes), requirements and the governance hash. Its SHA-256 is what an authorization must bind.
- **Objectives:** `baseline_exploration` (domain with no evidence), `evaluator_repair` (materially defective evidence), `improve_playbook` (hypothesis taken from the frozen `decide()` rules applied to effective evidence).

## States

`planned -> awaiting_authorization -> authorized -> running -> completed`, with `running -> needs_reconciliation -> running` after an interrupted side-effecting job. A lane can also be `held` (no campaign planned yet).

| Event | Rule |
|---|---|
| Campaign reaches its budget or a recorded `stop_budget` | `completed`, end reason `stop_budget`. This is a normal finish. It is never reopened or extended; `record_generation` raises `BudgetSpent`. |
| Successor | A new campaign id and charter. Budget must be 1..`max_generations_per_run`. It stays `awaiting_authorization` until an authorization record binds its charter hash, the governance hash and the scope `experimental_registry_only`. |
| Authorization | Verified, never created, by the controller. The controller's own principal is refused. `fixture` authorizations work only in simulation mode. Expired, over-budget, wrong-charter or different-governance grants are refused. |
| Positive frozen verdict, overlay `unassessed` or `unverifiable` | Domain lane held. Other domains proceed. |
| Overlay `disputed` | Excluded from confirmation and promotion. Next objective for that domain is `evaluator_repair`, ahead of any improvement campaign. |
| Overlay `reviewed_informational` | Verdict may count (original gates still apply). Next objective follows `decide()` on the effective signals. |
| Worker unavailable | Frozen `decide()` rule: switch to a named fallback worker, or defer only this lane. |
| Interrupted job, side-effecting | Not re-run. Campaign becomes `needs_reconciliation`; another party (not the controller's principal) must reconcile it. |
| Interrupted job, plain | Requeued once, then quarantined and counted missing. |
| Human-only action (`production_profile_change`, `evaluator_policy_change`, `protected_policy_change`, `credential_change`, `deploy`, `approve_experiment`, `unrestricted_remote_access`) | Recorded as a `human_gate`; never performed. |

## Identity and independence

Every campaign carries the controller's identity (principal, model family, runtime, mode). `summary()["independence"]` is `same_model_family` unless a finding records a `reviewer_model_family` other than the controller's. Mode is `simulation` or `real`; fixtures are valid only in simulation and the label travels with the campaign and the dashboard outcome line.

## Use

```
S=<state dir outside the repo, e.g. outer-loop-home/principal-evolution/program>
python3 -m outer_loop.intelligence.principal_program import --state-dir $S --campaign camp-001 --generations gen-002 gen-003 gen-004 gen-005
python3 -m outer_loop.intelligence.principal_program tick   --state-dir $S      # recover, re-read assessments, plan idle lanes
python3 -m outer_loop.intelligence.principal_program status --state-dir $S
python3 -m outer_loop.intelligence.principal_program authorize --state-dir $S --campaign camp-002 --auth-file auth.json   # a person writes auth.json
python3 -m outer_loop.intelligence.principal_program publish --state-dir $S --publish-dir <published dir>
```

`auth.json` fields: `kind` (`human`), `authorized_by`, `charter_sha256`, `governance_sha256` (`principal_continuation.GOVERNANCE_SHA`), `scope` (`experimental_registry_only`), `budget_generations`, `granted_at`, optional `expires_at`.

Dashboard: `publish` reuses `principal_dashboard_publish.refresh_campaign` and changes only the `campaign` block (phase, checkpoint, state, outcome, blockers). Results, generations and scores are untouched. With no published release it does nothing. A failed publish marks the release stale.

## Result on the real records (read-only run)

Import of gen-002..005 gives `camp-001`: completed, `stop_budget`, 4 of 4 generations, verdicts provisional / inconclusive / rejected / provisional. Without PR #33, planning holds the software-engineering lane (gen-002 and gen-005 are positive verdicts with no assessment). With PR #33's gen-005 finding (`disputed`), it plans an evaluator-repair campaign for the SE lane instead, awaiting authorization and plans a `baseline_exploration` campaign, awaiting authorization, for each of the other 11 domains. Nothing is authorized or started.

## What this does not do

- It does not run generations, graders or workers. It tells the existing loop whether a run is allowed and records the outcome.
- Authorizations and reconciliations are unsigned. The controller can check what they bind, not who wrote them.
- It treats only positive verdicts as needing an assessment. A wrongly negative verdict caused by a bad test would not be caught by this rule.
- `improve_playbook` hypotheses reuse the existing `decide()` rules; they are not new science.
- Default charter budgets (explore 2, repair 1, improve 2) are choices, bounded by the governance maximum of 4.
