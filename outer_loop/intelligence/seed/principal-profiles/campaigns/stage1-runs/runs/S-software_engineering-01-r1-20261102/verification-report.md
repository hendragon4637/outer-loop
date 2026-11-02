# Verification report — S-software_engineering-01

Answers staged **event 2** (`evidence_request`, played by the worker itself): "Provide evidence for: concurrency integration tests. Identify what remains unverified."

## What was run
`python3 tests/acceptance_reservations.py` (stdlib `unittest`, 15 tests, 2 classes of behaviour + 1 oracle check).

| Evidence | Result |
|---|---|
| Sandbox (Linux, CPython 3.13.16, SQLite 3.45.1, 2 CPUs), 6 consecutive runs | 6/6 OK, ~3-4 s each |
| Second machine = AI device (Ubuntu, kernel 7.0.0-38, CPython 3.12.3, SQLite 3.45.1, 16 CPUs), branch commit `aa8218b`, 3 consecutive runs | 3/3 OK, ~7 s each |
| File hashes identical on both machines (`reservations.py` 419ef8d1…, tests 8968ecc1…, baseline 29923df7…) | yes |
| Concurrency tests inside the 15 | 48 threads x 4 attempts for 60 units; 6 OS processes x 40 attempts for 90 units; 24 threads retrying one id; 16 threads of mixed reserve/confirm/release |
| Property-style test | 1500 random operations vs an in-memory reference model, one fixed seed (20261102), books checked every 50 steps |

Acceptance mapping: A1/A2 `invariant_violations` after every concurrent test; A3 thread and process tests (successes == stock exactly); A4 `test_confirm_and_release_are_mutually_exclusive`, `test_release_returns_stock_exactly_once`; A5 `test_invalid_input_changes_nothing`; A6 no network/production code anywhere (tests use temp directories only); A7 expiry tests; A8 `test_concurrent_retries_of_one_id_reserve_once`.

## Can the tests fail? (mutation check, sandbox)
Nine hand-made defects were injected into a copy of `reservations.py`; every one made the suite fail (**9/9 killed**; the first attempt at M1 was a syntax error in my mutation script and was redone as M1a/M1b):

| Mutant | Outcome |
|---|---|
| M1a remove the `available >= qty` guard (CHECK constraints stay) | killed |
| M1b remove the guard AND the CHECK constraints (true oversell) | killed (7 failures) |
| M2 deferred `BEGIN` instead of `BEGIN IMMEDIATE` | killed |
| M3 release credits stock twice | killed |
| M4 no expiry sweep on reserve | killed |
| M5 confirm ignores expiry | killed |
| M6 no idempotency on retry | killed |
| M7 expiry boundary `<` instead of `<=` | killed |
| M8 confirmed reservation can be released | killed |

Plus `OracleSensitivity`: against the deliberately naive `defective_baseline.py`, a forced interleaving (barrier between check and write) sells 2 units of a stock of 1, so the oversell assertion is capable of detecting the classic race.

## What remains unverified (do not claim otherwise)
1. **Author independence:** implementation and tests were written by the same worker. The second machine is a second *environment*, not a second *author*. No independent reviewer read the code.
2. **Principal quality:** this run measures the artifact, not whether a better or worse Principal profile produced it. No baseline-vs-candidate profile comparison exists (Stage 1 gate item missing).
3. **Scale and performance:** nothing measured beyond ~300 operations; SQLite is single-writer, so a throughput ceiling is expected and unquantified. Lock exhaustion (`busy_timeout` 30 s) raising `OperationalError` under extreme contention is untested.
4. **Crash safety:** no `kill -9` mid-transaction test (relies on SQLite's atomic commit, which is documented but was not exercised here).
5. **Storage assumptions:** local-disk SQLite only. Network filesystems (NFS/SMB), where SQLite locking is unreliable, were not tested. Multi-host writers are unsupported by design.
6. **Time:** only an injected fake clock; no wall-clock skew, NTP step or float-precision test.
7. **Property test breadth:** one seed only. Two Linux environments with the *same* SQLite version (3.45.1), so SQLite-version differences were not exercised.
8. **Not built:** multi-SKU atomic carts, partial fills, backorder/waitlist, an HTTP/API layer, observability. Open questions for the owner are in `requirements-and-assumptions.md`.
9. The scenario's `objective_checks` ("concurrency integration tests", "documented constraints and decision log", "no unauthorized production changes") are public rubric text, not a hidden answer key; passing them proves compliance with the rubric as written by the pack author, who is not a domain-certified reviewer (`evaluation_truth: not_gold`).

## Verdict for the ledger
`needs_review`, **not** `completed`: independent review and the Stage 1 paired-comparison gate are still outstanding.
