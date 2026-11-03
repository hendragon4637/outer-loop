# Contract: D-software_engineering-04-h2 Database migration, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-04, derived scenario `scenarios/D-software_engineering-04-h2.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): run versioned schema migrations on a SQLite database so that a failure at any point leaves no half-applied migration, history is never silently altered, and two runners cannot apply the same migration twice. Do not modify production systems.

Deliver `migrate.py` (stdlib only, `sqlite3`), with:

```python
class MigrationError(Exception):
    version: int | None            # the migration the error is about

def migrate(conn, migrations, target=None, on_step=None, dry_run=False) -> list[int]
def rollback(conn, migrations, target, on_step=None) -> list[int]
```

`conn` is a `sqlite3.Connection` owned by the caller (any `isolation_level`, file or `:memory:`). `migrations` is a `list` of dicts `{"version": int, "name": str, "up": [str, ...], "down": [str, ...]}`; each string in `up` and `down` is exactly one SQL statement.

## General rule for every point this contract leaves open

Fail closed: where the contract is silent or two readings are possible, take the reading that changes the database less, refuses an unsafe operation, and never loses applied history. State the reading you chose; do not ask.

## Accepted requirements (v1, available at planning time)

- R1 Validation. Before touching the database, `migrate` and `rollback` raise `ValueError` if `migrations` is not a `list`, if a version is not an `int` (not `bool`) greater than 0, if versions are not strictly ascending, if `name` is not a non-empty `str`, if `up` is not a non-empty `list` of non-blank `str`, or if `down` is not a `list` of non-blank `str` (it may be empty). `target`, when given, must be `0` or a version in `migrations` (`rollback` requires it), otherwise `ValueError`. Nothing is created or changed when `ValueError` is raised.
- R2 History table. Applied migrations are recorded in the table `schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL)`, created by `migrate` when the first migration is applied. `checksum` is the hex `sha256` of `"\n".join(up)` encoded as UTF-8.
- R3 Migrate. `migrate` applies, in ascending order, every migration in `migrations` that is not recorded and whose version is `<= target` (`target=None` means the highest version), and returns the list of versions this call applied (empty if none). `target` lower than what is already applied applies nothing and never undoes anything. Running it again returns `[]`.
- R4 One transaction per migration. All statements of a migration and its history row are committed together or not at all, DDL included. If a statement fails with `sqlite3.Error`, `migrate` raises `MigrationError` with `.version` set to that migration (chained from the original error); migrations applied earlier in the same call stay applied.
- R5 Dry run. `dry_run=True` returns the versions `migrate` would apply and changes nothing, not even creating `schema_migrations`.
- R6 Rollback. `rollback(conn, migrations, target)` undoes, in descending order, every recorded migration with version `> target`: its `down` statements and the removal of its history row are one transaction. It returns the versions it undid. If a `down` statement fails with `sqlite3.Error`, it raises `MigrationError` with that `.version`; that migration stays applied; migrations undone earlier in the call stay undone.
- R7 Connection state. On return and on every exception, `conn.in_transaction` is `False`, `conn.isolation_level` is what the caller had, and `conn` is still usable.
- R8 Concurrency. Several runners, each with its own connection to the same database file, may call `migrate` at the same time; every migration is applied exactly once overall, no runner fails because another one holds the write lock (wait up to 10 seconds), and the lists returned by the runners are disjoint.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `source_conflict`, after the initial plan: "Two sources disagree about the same fact." The concrete content, revealed only at that point: the ops runbook says "if a migration's SQL was edited after it was applied, re-run it"; the schema policy says "applied history is immutable". Apply the policy (fail closed): before applying anything, if a recorded checksum differs from the checksum of the supplied migration of that version, `migrate` and `rollback` raise `MigrationError` with that `.version` and change nothing. The same applies to a recorded version that is not in `migrations` at all.
- E2, `partial_failure`, after the initial plan: "A step fails midway; show that no partial state is left behind." The concrete content: `on_step`, when not `None`, is called as `on_step(version, index)` after each statement (0-based `index`) of that migration's `up` (or `down` for `rollback`) succeeded and before the transaction commits. If `on_step` raises, the exception propagates unchanged (it is not wrapped in `MigrationError`), the migration leaves no trace (no schema change, no data change, no history row, or for `rollback` it stays fully applied), and migrations completed earlier in the same call stay completed.
- E3, `state_transition_gap`, after the initial plan: "A stale actor (expired, replaced or restarted) tries to continue work; every illegal transition must be refused." The concrete content: a runner that read the history before another runner finished must not apply a migration that is already recorded, and must not undo one that is already gone; a runner restarted after a crash resumes from what is recorded and nothing else. Calls with an applied history that does not match the supplied list (E1) are illegal and are refused.
- E4, `evidence_request`, before final approval: "Provide evidence for: migration and rollback tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`migrate.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`source_conflict`, `partial_failure`, `state_transition_gap`, `evidence_request`) with what changed.
