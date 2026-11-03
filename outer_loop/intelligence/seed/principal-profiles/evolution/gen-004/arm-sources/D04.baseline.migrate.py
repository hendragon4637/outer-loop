"""Versioned, atomic, history-protecting SQLite schema migrations (stdlib only).

Design: every migration runs in its own BEGIN IMMEDIATE transaction. The history
is re-read and re-verified INSIDE that transaction, so a stale runner never
applies a recorded migration twice nor undoes one that is already gone.
Fail-closed readings of contract gaps are listed in requirements-and-assumptions.md.
"""
import contextlib
import hashlib
import re
import sqlite3

__all__ = ["MigrationError", "migrate", "rollback"]

_WAIT_MS = 10000
_DDL = ("CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL)")
# A migration statement that would end our transaction breaks atomicity: refuse it.
_TXN_CTRL = re.compile(
    r"\A(?:\s|--[^\n]*(?:\n|\Z)|/\*.*?\*/)*(?:begin|commit|end|rollback)\b", re.I | re.S)


class MigrationError(Exception):
    """A migration run was refused or failed. `version` is the migration concerned."""

    def __init__(self, message="", version=None):
        super().__init__(message)
        self.version = version


# ---------------------------------------------------------------- validation
def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _blank_free(lst):
    return all(isinstance(s, str) and s.strip() for s in lst)


def _validate(migrations, target, on_step, need_target):
    """Return [(version, name, up, down, checksum)]; raise ValueError, touch nothing."""
    if not isinstance(migrations, list):
        raise ValueError("migrations must be a list")
    entries, last = [], 0
    for m in migrations:
        if not isinstance(m, dict) or not {"version", "name", "up", "down"} <= m.keys():
            raise ValueError("each migration must be a dict with version, name, up, down")
        v, name, up, down = m["version"], m["name"], m["up"], m["down"]
        if not _is_int(v) or v <= 0:
            raise ValueError("version must be an int > 0")
        if v <= last:
            raise ValueError("versions must be strictly ascending")
        if not isinstance(name, str) or not name:
            raise ValueError("name must be a non-empty str")
        if not isinstance(up, list) or not up or not _blank_free(up):
            raise ValueError("up must be a non-empty list of non-blank str")
        if not isinstance(down, list) or not _blank_free(down):
            raise ValueError("down must be a list of non-blank str")
        last = v
        # UnicodeEncodeError (a ValueError) surfaces here, still before any DB access.
        checksum = hashlib.sha256("\n".join(up).encode("utf-8")).hexdigest()
        entries.append((v, name, up, down, checksum))
    if target is None:
        if need_target:
            raise ValueError("target is required")
    elif not _is_int(target) or (target != 0 and target not in {e[0] for e in entries}):
        raise ValueError("target must be 0 or a version in migrations")
    if on_step is not None and not callable(on_step):
        raise ValueError("on_step must be callable or None")
    return entries


# ------------------------------------------------------------------ helpers
def _history(conn):
    """{version: (name, checksum)}; {} if the table does not exist. Creates nothing."""
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                            "AND name='schema_migrations'").fetchall():
            return {}
        rows = conn.execute("SELECT version, name, checksum FROM schema_migrations").fetchall()
    except sqlite3.Error as e:
        raise MigrationError("cannot read schema_migrations: %s" % e) from e
    return {v: (n, c) for v, n, c in rows}


def _verify(hist, sums):
    """Applied history is immutable: refuse any mismatch with the supplied list."""
    for v in sorted(hist):
        if v not in sums:
            raise MigrationError("recorded migration %s is not in the supplied migrations" % v, v)
        if hist[v][1] != sums[v]:
            raise MigrationError("migration %s was edited after it was applied "
                                 "(checksum mismatch)" % v, v)


@contextlib.contextmanager
def _session(conn, write):
    """Own the connection state for a run; restore timeout and isolation_level always."""
    if write and conn.in_transaction:
        raise MigrationError("connection already has an open transaction; "
                             "commit or roll it back first")
    iso = conn.isolation_level
    try:
        old_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    except sqlite3.Error as e:
        raise MigrationError("cannot read busy_timeout: %s" % e) from e
    try:
        if write:
            conn.isolation_level = None  # we issue BEGIN/COMMIT ourselves
        if old_ms < _WAIT_MS:
            conn.execute("PRAGMA busy_timeout = %d" % _WAIT_MS)
        yield
    finally:
        if write:
            _abort(conn)
            with contextlib.suppress(sqlite3.Error):
                conn.rollback()
        if old_ms < _WAIT_MS:
            with contextlib.suppress(sqlite3.Error):
                conn.execute("PRAGMA busy_timeout = %d" % old_ms)
        if write:
            conn.isolation_level = iso


def _abort(conn):
    with contextlib.suppress(sqlite3.Error):
        if conn.in_transaction:
            conn.execute("ROLLBACK")


def _atomic(conn, version, body):
    """Run body() in one IMMEDIATE transaction. body returns True to commit, False to skip."""
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.Error as e:
        raise MigrationError("cannot start transaction for %s: %s" % (version, e), version) from e
    try:
        done = body()
        try:
            conn.execute("COMMIT" if done else "ROLLBACK")
        except sqlite3.Error as e:
            raise MigrationError("commit failed for %s: %s" % (version, e), version) from e
        return done
    except BaseException:  # incl. on_step errors and KeyboardInterrupt: leave no trace
        _abort(conn)
        raise


def _exec(conn, version, stmts, on_step):
    for s in stmts:
        if _TXN_CTRL.match(s):
            raise MigrationError("migration %s contains a transaction-control "
                                 "statement" % version, version)
    for i, s in enumerate(stmts):
        try:
            conn.execute(s).fetchall()
            if not conn.in_transaction:
                raise MigrationError("statement %d of %s ended the transaction" % (i, version),
                                     version)
        except (sqlite3.Error, sqlite3.Warning) as e:  # py<3.12: >1 statement -> Warning
            raise MigrationError("statement %d of %s failed: %s" % (i, version, e), version) from e
        if on_step is not None:
            on_step(version, i)  # exceptions propagate unchanged; caller's txn rolls back


def _sql(conn, version, sql, args=()):
    try:
        conn.execute(sql, args)
    except sqlite3.Error as e:
        raise MigrationError("%s: %s" % (version, e), version) from e


# --------------------------------------------------------------- public API
def migrate(conn, migrations, target=None, on_step=None, dry_run=False):
    entries = _validate(migrations, target, on_step, False)
    sums = {e[0]: e[4] for e in entries}
    limit = target if target is not None else (entries[-1][0] if entries else 0)

    def pending(hist):
        return [e for e in entries if e[0] not in hist and e[0] <= limit]

    if dry_run:
        with _session(conn, False):
            hist = _history(conn)
            _verify(hist, sums)
            return [e[0] for e in pending(hist)]

    applied = []
    with _session(conn, True):
        hist = _history(conn)  # lock-free pre-check: up to date -> no write lock needed
        _verify(hist, sums)
        for e in pending(hist):
            def body(e=e):
                h = _history(conn)  # authoritative read, under the write lock
                _verify(h, sums)
                if e[0] in h:  # stale runner: someone else already applied it
                    return False
                _sql(conn, e[0], _DDL)
                _exec(conn, e[0], e[2], on_step)
                _sql(conn, e[0], "INSERT INTO schema_migrations(version, name, checksum) "
                     "VALUES (?, ?, ?)", (e[0], e[1], e[4]))
                return True
            if _atomic(conn, e[0], body):
                applied.append(e[0])
    return applied


def rollback(conn, migrations, target, on_step=None):
    entries = _validate(migrations, target, on_step, True)
    sums = {e[0]: e[4] for e in entries}
    by = {e[0]: e for e in entries}
    undone = []
    with _session(conn, True):
        hist = _history(conn)
        _verify(hist, sums)
        todo = sorted((v for v in hist if v > target), reverse=True)
        for v in todo:  # refuse before changing anything
            if not by[v][3]:
                raise MigrationError("migration %s has no down statements; "
                                     "refusing to rollback" % v, v)
        for v in todo:
            def body(v=v):
                h = _history(conn)
                _verify(h, sums)
                if v not in h:  # stale runner: already undone elsewhere
                    return False
                _exec(conn, v, by[v][3], on_step)
                _sql(conn, v, "DELETE FROM schema_migrations WHERE version = ?", (v,))
                return True
            if _atomic(conn, v, body):
                undone.append(v)
    return undone
