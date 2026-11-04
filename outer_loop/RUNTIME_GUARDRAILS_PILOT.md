# Runtime adherence guardrails — pilot

This is a **scoped pilot**, not a new orchestrator. The deployed factory's
master branch and sealed benchmark evidence are unchanged by this PR.

## Why

The v0.3 dependency catalog validates claims about *where* capabilities should
run but does not enforce execution. Legacy code still attempts to start Ubuntu
OpenCode and Promptfoo, even though current factory policy uses approved
Claude Desktop/human/cloud LLM clients and Ubuntu only for deterministic tasks.

## Configuration

Set `OUTER_LOOP_RUNTIME_GUARDS=strict` **only in an isolated test process**
after evaluating the current jobs and snapshotting rollback configuration.
The default is `observe` for compatibility with legacy harness regression
tests and sealed evaluations.

In strict mode:
- `harness_supervisor._run_opencode` refuses legacy OpenCode before spawn.
- `evaluation_runner.run_promptfoo_eval` refuses the legacy Promptfoo path
  before spawn. This is not a blanket ban on Promptfoo used for offline
  evaluation in a separate approved runtime.
- `intelligence.campaigns.Executor.execute` rejects direct OpenCode/Promptfoo
  command executables. Python wrappers and arbitrary executable scripts are
  **not** guaranteed to be intercepted.
- `job_worker.resolve` denies dynamic `OUTER_LOOP_WORKER_EXTRA_TARGETS`
  entrypoints, but preserves built-in targets for deterministic workloads.

The new `check_workflow_contract` function checks declared primary method,
selected capabilities, method receipt, all six evidence stages, matching
promoted/audited artifact hash and different builder/reviewer identifiers.
**It is not yet wired into task promotion or MCP authorization.** It only checks
receipt shape, not authentic source or the actual invocation of a Claude Skill.

## Critical gaps / separate approval required

- `outer_loop/shell_mcp.py` still deliberately supports unrestricted shell
  commands when enabled, so it can bypass this Python-level guard. **Strict
  mode is not a machine-wide security boundary**. For real enforcement,
  restrict/disable full-shell MCP and use a separately permissioned command
  allowlist; never claim that this PR alone prevents all Ubuntu LLM processes.
- Existing MCP server and project-specific callers may still require the
  legacy Promptfoo evaluator; under strict mode those evaluations fail closed.
  Test task flows and agree on an approved reviewer adapter **before enabling
  strict mode in production**.
- Claude Desktop Project instructions cannot force a remote Claude Code Skill
  to run. Require an invocation receipt from the actual client and verify it
  independently at the next lifecycle gate.
- No new Graphify/OpenMetadata ingestion is included. Their seed mappings are
  not a substitute for verified live services or a trusted workflow guard.

## Claude Desktop isolated verification

1. On the AI device check `git status`, deployed SHA, active jobs, runtime
   configuration and which MCP clients expose general shell access.
2. Clone the PR to a disposable location; do not edit production.
3. Run `python -m pytest -q tests outer_loop/tests` and
   `python -m pytest -q tests/test_runtime_guardrails.py`.
4. Exercise both `observe` and `strict` modes with a fake OpenCode binary
   and fake Promptfoo executable. In strict mode they MUST NOT be invoked.
5. Check direct campaign command executors, optional methodology fallback,
   incorrect artifact hashes, same-session "independent" audit and
   missing-stage receipts.
6. Test the real supported Claude client Skill invocation path separately.
7. Verify an existing Inner/Outer Loop project can operate without the legacy
   Ubuntu LLM subprocesses; report any missing approved reviewer adapter.
8. Do not merge, restart services or deploy without human approval.

Promotion prerequisites: full tests pass, no sealed evidence changes, no
unreviewed shell bypass falsely called secure, and a verified current-runtime
alternative for every required LLM-driven stage.

Rollback: unset `OUTER_LOOP_RUNTIME_GUARDS` or set it to `observe` in the
isolated testing process. After any later approved deployment, revert the
commit through the established Git rollback procedure.
