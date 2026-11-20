# PR #110 — integrated P0-P2 implementation specification

Source baseline: GitHub master cf6dffad0cc8f2660e1eec7c7ee131e9901d0d3c.
The source changes are candidates. No AI-device deployment, live Claude
run, real parallel-agent proof or independent audit is claimed.

## Research references
- https://code.claude.com/docs/en/goal — native /goal requires Claude Code 2.1.139+, model-evaluated completion sees transcript but not independent file state, works in -p, persists only within a session.
- https://code.claude.com/docs/en/cli-reference — --append-system-prompt-file preserves default tool/safety guidance; stream-json is appropriate for long headless sessions.
- https://code.claude.com/docs/en/sub-agents — subagents can have distinct contexts and restricted tool lists; actual spawn and permissions need runtime evidence.
- https://code.claude.com/docs/en/settings — inspect effective hook/permission policies, not just user settings.

## P0 — goal-aware delegation
Keep existing Principal, task/manifest/Plannotator, jobstore and gates.
Once OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1=1, every delegated Claude Code task,
including simple tasks, requires the validated goal contract from
EXECUTOR_GOAL_DELEGATION_V1.md. The worker produces a bounded native /goal
instruction and an appended private full-task prompt file. Missing contract,
stale run/thread, missing CLI, over-budget, resume and disabled sandbox
conditions fail closed. A process self-PASS is never external acceptance.
This PR does not enable goal mode or Executor lifecycle handoff.

## P1 — specialized roles, audit and playbook learning proposals
internal_role_plan_v1 declares four internal roles: Executor Lead, Builder,
Tester and Internal Reviewer. After a pinned Builder commit, Tester and Internal
Reviewer MAY inspect in parallel when their actual tools are read-only, but
real parallelism remains UNVERIFIED until native session receipts are observed.
The internal reviewer is NOT an external authenticated reviewer.

Existing FIES eligibility decisions and the experimental Principal Evolution
registry are reused. learning_handoff_v1 produces read-only proposals from
NEWEST verified, candidate_eligible learning decisions. The proposal pins
receipt, decision, policy, base/head and finding IDs; no raw finding text,
no execution, no model call, no playbook write, no automatic promotion.
New MCP: real_project_learning_playbook_proposals(limit,cursor).
Proposals are decision inputs for Principal/owner selection of an isolated
baseline/candidate comparison with frozen holdouts, equal budget and a
separate review. They do not initiate the experiment.

## P2 — live visibility without replacing dashboards
Existing performance dashboard is a 15-minute static, private FIES projection
using the existing portal; Principal dashboard is likewise read-only.
job_list/job_status/rails_snapshot already expose operational records.
New bounded MCP: factory_operations_snapshot_v1(limit). It reuses
job_list + rails_snapshot(heartbeat=False) + worker heartbeat, reports
counts/statuses and selected job metadata only, redacts args/results/error
strings, performs no writes, and explicitly reports individual-agent
conversations NOT_INSTRUMENTED and steering NOT_VERIFIED. This does NOT
turn the HTML dashboard into a live control plane.

## Testing in clean disposable checkout
python -m compileall -q outer_loop
python -m pytest -q tests/test_goal_delegation_v1.py tests/test_factory_integrated_p0_p2_v1.py
python -m pytest -q tests/test_real_project_learning.py tests/test_real_project_learning_corrective.py
python -m pytest -q tests/test_factory_system_smoke.py tests/test_factory_smoke_report.py
python -m pytest -q tests/test_factory_performance.py tests/test_factory_performance_candidate.py
python -m pytest -q

Test negative/denial paths, schema compatibility, idempotency and safe offline
replays. Record all exit codes, skipped cases, source SHA and evidence hashes.
Static or simulated success does not establish real Claude /goal or E2E
multi-agent execution. Real canary requires explicit approval and quota,
confirmed CLI/hook compatibility, hardened OS-level sandbox and a new
disposable project/worktree. Do not touch existing paused project.

## Safety / rollout
Production previously reported OUTER_LOOP_SANDBOX_DISABLED=1. New goal mode
refuses this configuration. Do NOT blindly unset this value, disable hooks
restrictions or bypass strict MCP identity to make a canary pass.
OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT remains OFF until separately
verified positive trusted handoff. Preserve zero swap, CAS originals,
catalog, jobstore, checkpoints, FIES, RAIB quality history and portal.
No OpenCode, Promptfoo, paid API keys or local inference.

Source PR approval, independent reviewer and owner authorization remain
required before merge/deploy and playbook promotion. The Bridge/Claude
remote agent may fix tests on the same PR but never impersonate a reviewer
or silently override branch protection.

Completion tiers must remain distinct: (1) source PR tested/reviewed;
(2) code merged/deployed with flags OFF; (3) native /goal canary independently
observed; (4) true Principal-to-Executor-to-Auditor E2E factory acceptance.
