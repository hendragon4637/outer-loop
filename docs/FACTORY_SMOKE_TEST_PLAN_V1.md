# Factory E2E smoke suite v1 — execution, coverage and reporting

## Research findings

The audit identified strong existing **component** tests for strict lifecycle,
Executor vNext, RAIB, FIES, playbook activation, and real-project learning.
The missing reusable deliverable was a single cross-component smoke scenario
set with explicit role separation, deterministic isolation and a report that
does not overclaim live production readiness.

Design decisions are based on:
- Pytest temporary-path, monkeypatch and parametrized fixtures:
  https://docs.pytest.org/en/stable/how-to/tmp_path.html
- LangGraph checkpoints, thread identity, interrupts and resume replay:
  https://docs.langchain.com/oss/python/langgraph/persistence
  https://docs.langchain.com/oss/python/langgraph/interrupts
- OWASP actor/resource/action authorization matrix and negative testing:
  https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Testing_Automation_Cheat_Sheet.html
  https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Regression_Testing_Cheat_Sheet.html
- OWASP least-privilege role boundaries:
  https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html

These references justify the approach, not an assertion that this
implementation has passed tests on the AI device. A PR is development output.

## Architecture and runtime constraints

The runner invokes only the dedicated pytest file and writes its artifacts
in a new directory outside the repository and production runtime.

  python -m outer_loop.factory_smoke_runner
  python -m outer_loop.factory_smoke_runner --output-dir /tmp/my-new-smoke-report

**Do not run with elevated privileges**. Use an isolated developer/staging
checkout and current test venv. It does not need remote credentials, paid
LLM inference, browser automation, Docker/Podman or a live Plannotator.
No executable shell scripts, network calls or real owner project IDs appear
in the test fixtures.

Runner implementation: outer_loop/factory_smoke_runner.py
Scenarios: tests/test_factory_system_smoke.py
Runner unit tests: tests/test_factory_smoke_report.py
Role contract: outer_loop/registries/factory_role_scope_v1.json
Coverage contract: outer_loop/registries/factory_smoke_coverage_v1.json
Role/lifecycle: docs/FACTORY_ROLE_AND_LIFECYCLE_SPEC_V1.md

## Role and lifecycle diagrams

  Owner manifest approval -> Principal MCP-first orchestration
    -> backlog + playbook + RAIB reference selection
    -> run_start (factory checkpoint/worktree)
    -> Executor enqueue (durable jobstore)
    -> Builder + Tester + internal Reviewer (simulated in smoke)
    -> evidence manifest + pinned commit
    -> run_resume (direct graph fixture, not trusted vNext handoff)
    -> independent Reviewer (simulated receipt)
    -> graph promote OR escalate
    -> FIES/REA observe record (not independent self-improvement)

The simulated happy and failing paths both use REAL temporary Git
repositories, graph checkpoints and FIES stores. This is stronger than a
pure fake state-machine test but weaker than a real independent external
review, production merge/deployment, or live Principal orchestration.

## Smoke cases and acceptance expectations

| Case | Positive / negative | Expected |
|---|---|---|
| SC-01 Principal & roles | Positive | MCP-first contract and every documented actor present |
| SC-02 MCP identity | Both | Reviewer can read, cannot build; builder cannot review; conflicting credentials denied |
| SC-03 Strict graph happy path | Both | Real run_start; malformed builder receipt rejected; independent-labelled fixture review; promoted Git commit; FIES and observe receipt |
| SC-04 Review failure | Negative | Failed criterion escalates and does not promote |
| SC-05 Durable Executor | Positive | Queue dedup, one worker job, mocked Claude, real EvidenceRun and simulated Plannotator read-back; factory remains awaiting harness |
| SC-06 Job recovery | Negative | Wrong-owner finish, stale second finish rejected; correct lease succeeds |
| SC-07 RAIB | Both | Rights-confirmed ZIP, all member digests, stable extraction receipt, multi-category FOUND/GAP, approved-only excludes PENDING, no false preview |
| SC-08 Chart safety | Both | Embedded Vega spec accepted; external URL rejected before rendering |
| SC-09 Handoff guard | Negative | Feature-disabled lifecycle handoff refuses all use |
| SC-10 North Star/playbook | Both | Real structured North Star edit, backlog interrupt, denied unapproved activation, simulated approval/invocation, run admission |

**Explicitly unsupported as verified-live claims**: LIVE-01..LIVE-10 in the
coverage manifest, including real Claude/GUI/independent tokens/positive
trusted vNext handoff, native rendering, OS sandbox, remote Git, and real
self-improvement.

## Report semantics

The runner outputs:
- report.json: versioned manifest of CASE PASS/FAIL/SKIP/NOT_TESTED, source
  Git SHA, evidence class and explicit LIVE not-verified entries.
- report.md: human-readable table, limits, and evidence hashes.
- junit.xml: machine-readable original pytest results.
- pytest.log: raw test stdout/stderr with SHA256 in report.

A case PASS means ONLY that its listed test body completed. It does
not mean the Principal or external Reviewer really ran. A status
OFFLINE_SMOKE_PASS_NOT_PRODUCTION_E2E means all targeted cases passed.
Any missing case, skip, test exit nonzero, parser error or timeout MUST NOT
report a full pass. A report should remain available for replay/audit without
embedding credentials.

Production report needs separate fields:
- GitHub PR/merge status and actual deployed SHA
- tool/role live visibility and observable client identity where available
- real Plannotator thread/read-back + GUI screenshot
- real source/derivative hashes and actual native render
- current service health, zero-swap, sandbox status
- independent signed/reviewer evidence or NOT_VERIFIED
- factual evaluation/approval blockers, not simulated references.

## Commands for the Bridge

Stage in an isolated checkout as user aipc:

  python -m compileall -q outer_loop tests/test_factory_system_smoke.py tests/test_factory_smoke_report.py
  python -m pytest -q tests/test_factory_smoke_report.py
  python -m outer_loop.factory_smoke_runner
  python -m pytest -q

The runner itself executes dedicated tests and produces its report. The full
test suite is separate and should be recorded as its own evidence source.
Run the runner twice to fresh output directories and verify equivalent
case outcomes; source-revision/hashes may differ for incidental git commit
timestamps in temporary fixtures, which do not affect pass status.

On production, **read-only verification only**, from existing authenticated
MCP tools/health checks; do not invoke mutating test fixtures there. No
unknown live changes are authorized by a smoke report.

## Forward upgrade criteria

First verify this test suite in the Bridge and fix confirmed false positives,
false negatives and environment assumptions. Then consider a supported,
opt-in CI job that runs offline smoke only (no secrets), after verifying
private repository Actions quotas. Maintain separate device evidence checks.
Extending trusted approval/test authentication is a distinct governance PR,
not a change to the smoke fixture that bypasses the current disabled flag.
