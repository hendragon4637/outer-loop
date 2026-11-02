# Decision and handoff log — S-software_engineering-01 (run `S-software_engineering-01-r1-20261102`)

Times are UTC from the ledger/clock (run began 12:44:03Z, this log closed ~12:52Z). Events marked *synthetic* were played by the worker; there was no real stakeholder.

| # | Decision / event | Why | Evidence |
|---|---|---|---|
| D1 | Ran Stage 1 scenario S-01 (partition `development` under the integration-time partition proposal, so no holdout was spent). | Cheapest informative first run; keeps holdout scenarios S-04/S-07 untouched. | `register_pack.py` partition table |
| D2 | Worker = Claude proxy in a Claude Code cloud session, not Claude Desktop, not OpenCode. | OpenCode free quota exhausted today (owner); Desktop not headlessly callable; existing system allows another worker. | `approach-and-method-selection.md` |
| D3 | Verified scenario sha256 `536461ca…0b60716` == MANIFEST before use. | Pack instruction step 1. | `sha256sum scenario.json` |
| D4 | Plan v1 with alternatives and acceptance criteria written first. | Pack instruction step 3: inject events only after the plan. | `requirements-and-assumptions.md` |
| E1 | *Synthetic* event `missing_requirement` injected after Plan v1. | Scenario script. | same file, "Event 1" |
| D5 | Bound two gaps rather than guess the author's: reservation expiry (TTL, lazy sweep) and idempotent retries (id = idempotency key). Plan v2. | Both are decision-critical for a reservation system; unspecified behaviour would be invented silently. | same file, Plan v2 |
| D6 | SQLite single conditional UPDATE inside `BEGIN IMMEDIATE`, plus CHECK constraints; stdlib only. | Correct across threads and processes with no new dependency or service. | `artifact/reservations.py` |
| D7 | Wrote code before tests (not strict TDD) and compensated with mutation testing: 9/9 mutants killed. | Honest method record; tests proven able to fail. | `verification-report.md` |
| D8 | Named the suite `acceptance_reservations.py`, not `test_*.py`. | A bare `pytest` at the repo root would otherwise collect run artifacts; also pytest hit an unrelated repo plugin import (`langgraph`) in the sandbox. Run with plain `python3`. | direct run 15/15 |
| E2 | *Synthetic* event `evidence_request` before final approval. | Scenario script. | `verification-report.md` |
| D9 | Ran the suite on the AI device as a second environment (3/3 OK, identical file hashes). | Pack asks for independent re-execution where feasible. | verification report table |
| D10 | Recorded ledger status `needs_review`, not `completed`. | Pack: `completed` only after independent checks and evidence; author-independence and paired-comparison gate items are missing. | ledger + `RUN_TEMPLATE.md` |

## Handoff (to the human owner / an independent evaluator)
1. **Independent review needed:** someone other than this worker should read `artifact/reservations.py` and try to break it (especially: kill -9 mid-transaction, NFS, 100+ processes, multi-SKU).
2. **Stage 1 gate (config/stages.json) is NOT met.** Met: no unauthorized production change; independent-environment re-run (not independent author). Missing: (a) real executor end-to-end through the intended Principal (this was a proxy worker); (b) author-independent objective tests; (c) a paired baseline/candidate **profile** comparison. Do not advance to Stage 2 on this evidence.
3. **Open product questions:** TTL default, multi-SKU carts, single vs multi-host writers.
4. **Approvals:** none requested; none given. No production system touched, no credentials used.
5. **Next experiment (candidate-only, not applied):** run S-01 again with the Principal on Claude Desktop (mailbox adapter or manual) using the unmodified SE playbook as baseline and the same playbook plus one allowlisted change as candidate, with tests written by a separate evaluator before either runs.
