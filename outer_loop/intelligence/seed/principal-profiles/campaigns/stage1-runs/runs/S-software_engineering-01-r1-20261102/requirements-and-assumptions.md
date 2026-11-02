# Requirements and assumptions — S-software_engineering-01 (Inventory reservation service)

Run `S-software_engineering-01-r1-20261102`. Scenario sha256 `536461ca…0b60716` verified against MANIFEST before starting. Scenario is synthetic; everything below is written by the worker, not supplied by a client.

## Plan v1 (written BEFORE the staged stakeholder event is injected, 2026-11-02 12:4x UTC)

**Request (verbatim goal):** a reviewable inventory reservation service; primary objective: prevent overselling under concurrent updates; state assumptions, evidence sources, alternatives, risks, acceptance tests; no production changes.

**Scope v1:** a small Python module `reservations.py` over SQLite (stdlib only) with: add stock, reserve (qty of a SKU for a reservation id), confirm, release, available.

**Alternatives considered:**
| Option | For | Against | Decision |
|---|---|---|---|
| In-process `threading.Lock` around an in-memory dict | trivial | breaks with more than one process or worker; state lost on restart | rejected |
| Read available, then write (check-then-act) in SQL | simple | classic race: two callers both see stock and both decrement | rejected (this is the defect the tests must catch) |
| One atomic SQL statement `UPDATE … SET available = available - q WHERE sku=? AND available >= q`, each operation in an immediate (write-locking) transaction | correct across threads and processes, no external service | SQLite is single-writer; throughput ceiling; not a distributed design | **chosen** |
| Row locks in Postgres / Redis scripts | scales out | needs infrastructure that is not available or authorized here | out of scope; noted as upgrade path |

**Acceptance criteria v1 (testable):**
1. A1 Never oversell: after any interleaving, `available >= 0` and confirmed + active reservations of a SKU never exceed total stock added.
2. A2 Conservation: `available + active + confirmed == total stock added` at all times (nothing created or lost).
3. A3 Concurrency: N threads and M processes racing for a scarce SKU produce exactly `stock` successes.
4. A4 Release returns stock exactly once; confirm and release are not both possible for one reservation.
5. A5 Invalid input (qty <= 0, unknown SKU, non-integer) is rejected without changing state.
6. A6 No production system, credential or external service is touched.

**Assumptions v1:** single SQLite file shared by all callers on one host; quantities are positive integers; reservation ids are chosen by the caller; time is not yet modelled.

**Open questions v1:** none identified yet (to be challenged at the first stakeholder event).
