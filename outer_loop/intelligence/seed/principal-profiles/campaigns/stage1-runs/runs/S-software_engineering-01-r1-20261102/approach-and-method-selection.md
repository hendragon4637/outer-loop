# Approach and method selection — S-software_engineering-01

## Who ran this (so nobody over-reads the evidence)
- **Executor:** Claude (`claude-sonnet-5-5` configured; serving model may differ) in a Claude Code cloud session, acting as an **AI proxy worker**. Not the Claude Desktop Principal, not OpenCode, not an unattended callable runtime. Selected because OpenCode's free quota is exhausted today (owner note) and the Principal Desktop cannot be driven headlessly.
- **Principal profile in force:** Software Engineering playbook from the v0.3 pack (`domains/01-software-engineering.md`), a *proposal*, not an adopted operational profile. Repo base at run time: master `62d56d6`.
- **Repo/commit:** this folder, committed on branch `feat/principal-180-scenarios`.

## Method actually used
The playbook's lead methods are BMAD and Matt Pocock's `diagnosing-bugs` / `tdd` / `code-review`. Those skills are *visible* in this session but **none was invoked**. The pack's instructions allow "a lighter manual workflow depending on task", and this is a ~200-line single-module task. What was really done, in order:
1. Verified the scenario file hash against the pack MANIFEST.
2. Wrote Plan v1 with alternatives and testable acceptance criteria **before** the staged event (`requirements-and-assumptions.md`).
3. Injected event 1 (missing requirement) and bounded two gaps (expiry, idempotent retries) → Plan v2.
4. Wrote the implementation, then the acceptance suite. **This was not strict test-first TDD**: code came before tests. The tests were then hardened by mutation testing (below), which is the substitute evidence that they can fail.
5. Mutation-tested the implementation (9 hand-made mutants; see `verification-report.md`).
6. Ran the suite on a second machine (AI device).
7. Injected event 2 (evidence request) and answered it in `verification-report.md`.

## Alternatives for the concurrency control (decision in Plan v1)
Process-local lock (rejected: multi-process), check-then-act SQL (rejected: the classic race, kept only as `artifact/defective_baseline.py` to prove the tests can see it), **single conditional UPDATE inside `BEGIN IMMEDIATE`** (chosen), external store with row locks / scripts (out of scope, needs infrastructure not authorized here).

## Why this is not the "baseline vs candidate" comparison
The Stage 1 gate asks for a paired baseline/candidate comparison of *Principal profiles*. `defective_baseline.py` versus `reservations.py` is **not** that: it is an oracle-sensitivity check (can the test detect an oversell at all?). No candidate playbook change was produced or compared in this run, so that gate item is **not met**.

## Tools and approvals
Used: Python 3.13 (sandbox) / 3.12.3 (AI device), sqlite3, pytest not required (unittest). No MCP, no network, no credentials, no production system. No installs. No approvals requested; none needed.
