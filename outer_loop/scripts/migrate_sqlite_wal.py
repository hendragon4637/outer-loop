"""
One-time (but safe to re-run) migration: switches outer_loop's existing
checkpoint sqlite files over to WAL journal mode + a real busy_timeout,
the same settings graph._apply_sqlite_concurrency_pragmas now applies to
every *new* connection this server opens (see graph.py, backlog_graph.py,
northstar_graph.py). Running this script is only needed to bring
existing, already-deployed db files in line immediately -- if you skip
it, the next time the outer_loop MCP server process restarts and opens
these files itself, it applies the same pragmas on connect anyway. This
script exists for people who want it done now, while the server is
stopped, with an explicit backup and before/after verification, rather
than waiting for the next restart to do it implicitly.

What it does to each db file, in order:
  1. Copies it to <path>.bak-<timestamp> (never overwritten, never
     deleted by this script -- that's your rollback).
  2. Runs `PRAGMA integrity_check` and records the table list + row
     counts, BEFORE touching anything.
  3. Sets `PRAGMA journal_mode=WAL` and `PRAGMA synchronous=NORMAL`.
  4. Re-runs `PRAGMA integrity_check` and re-counts every row, and
     hard-fails (non-zero exit, backup left in place) if anything
     differs from step 2 -- these pragmas don't touch row data, so a
     mismatch here means something else is wrong and you should not
     trust the result; restore the .bak file.
  5. Prints a summary.

Usage:
    python -m outer_loop.scripts.migrate_sqlite_wal
        (defaults to the three well-known files under --base-dir,
        default ".", same default BASE_DIR mcp_server.py itself uses:
        checkpoints.db, backlog.db, northstar.db)

    python -m outer_loop.scripts.migrate_sqlite_wal --base-dir /path/to/outer_loop/data

    python -m outer_loop.scripts.migrate_sqlite_wal path/to/some.db another.db
        (explicit paths instead of the three defaults)

Idempotent: running it again on a file already in WAL mode with the
same busy_timeout is a cheap no-op pass (still makes a fresh backup and
still re-verifies, by design -- the point is to never have to reason
about whether it's "safe" to run again).

Does NOT require stopping the outer_loop MCP server first, but it's
recommended: this script opens each file with its own short-lived
connection, so running it against a db the server has open concurrently
works in WAL mode (that's the whole point of WAL) but is still extra,
unnecessary contention during a one-time maintenance step.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB_NAMES = ("checkpoints.db", "backlog.db", "northstar.db")


def _table_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return sorted(r[0] for r in rows)


def _row_counts(conn: sqlite3.Connection, tables: list[str]) -> dict[str, int]:
    # Table names here come from sqlite_master itself (the caller always
    # passes _table_names(conn)'s own result), never from user input --
    # the f-string is safe for that reason, same trust boundary any
    # sqlite_master-driven introspection relies on.
    counts: dict[str, int] = {}
    for table in tables:
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return counts


def _integrity_check(conn: sqlite3.Connection) -> str:
    return conn.execute("PRAGMA integrity_check").fetchone()[0]


def _snapshot(db_path: Path) -> tuple[str, list[str], dict[str, int]]:
    conn = sqlite3.connect(str(db_path))
    try:
        integrity = _integrity_check(conn)
        tables = _table_names(conn)
        counts = _row_counts(conn, tables)
        return integrity, tables, counts
    finally:
        conn.close()


def migrate_one(db_path: Path, busy_timeout_ms: int) -> bool:
    """Returns True on success. Prints its own progress/result; never
    raises for an expected failure (a bad integrity check, a mismatch
    after migrating) -- those are reported and treated as this
    function returning False, so main() can continue to the next file
    and still exit non-zero overall."""
    print(f"\n=== {db_path} ===")
    if not db_path.exists():
        print("  skip: file does not exist (nothing to migrate)")
        return True

    before_integrity, before_tables, before_counts = _snapshot(db_path)
    if before_integrity != "ok":
        print(f"  ABORT: integrity_check failed BEFORE any change: {before_integrity!r}")
        print("  Not touching this file. Investigate/restore from your own backups first.")
        return False
    print(f"  before: integrity=ok, tables={before_tables}, row_counts={before_counts}")

    backup_path = db_path.with_name(
        f"{db_path.name}.bak-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    )
    shutil.copy2(db_path, backup_path)
    print(f"  backup written: {backup_path}")

    conn = sqlite3.connect(str(db_path))
    try:
        mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
    finally:
        conn.close()
    print(f"  journal_mode now: {mode} (busy_timeout={busy_timeout_ms}ms, synchronous=NORMAL)")

    after_integrity, after_tables, after_counts = _snapshot(db_path)
    if after_integrity != "ok" or after_tables != before_tables or after_counts != before_counts:
        print("  ABORT: post-migration verification does NOT match pre-migration snapshot.")
        print(f"    integrity: before=ok after={after_integrity!r}")
        print(f"    tables:    before={before_tables} after={after_tables}")
        print(f"    counts:    before={before_counts} after={after_counts}")
        print(f"  Your original data is untouched in the backup: {backup_path}")
        print(f"  Restore it with: cp {backup_path} {db_path}")
        return False

    print("  OK: integrity check, table list, and every row count are unchanged.")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "paths", nargs="*",
        help="explicit db file paths to migrate; if omitted, uses the three well-known "
             "files (checkpoints.db, backlog.db, northstar.db) under --base-dir",
    )
    parser.add_argument(
        "--base-dir", default=".",
        help="directory the three default db files live under, when no explicit paths "
             "are given (default: current directory -- same default BASE_DIR mcp_server.py "
             "itself uses when OUTER_LOOP_BASE_DIR isn't set)",
    )
    parser.add_argument(
        "--busy-timeout-ms", type=int, default=30000,
        help="busy_timeout to set, in milliseconds (default: 30000 -- keep this in sync "
             "with OUTER_LOOP_SQLITE_BUSY_TIMEOUT_MS in your .env if you've overridden it, "
             "so this migration leaves the file matching what the server will use on its "
             "own next connect anyway)",
    )
    args = parser.parse_args(argv)

    if args.paths:
        targets = [Path(p) for p in args.paths]
    else:
        targets = [Path(args.base_dir) / name for name in DEFAULT_DB_NAMES]

    results = [migrate_one(p, args.busy_timeout_ms) for p in targets]

    print("\n=== summary ===")
    for path, ok in zip(targets, results):
        print(f"  {'OK  ' if ok else 'FAIL'}  {path}")

    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
