"""Versioned SQLite schema migrations (stdlib only).

One transaction per migration (BEGIN IMMEDIATE), history in schema_migrations,
fail closed on any history/list mismatch.  See requirements-and-assumptions.md
for the readings chosen where the contract is open.
"""
import hashlib
import re
import sqlite3
from collections import namedtuple
from contextlib import contextmanager

_WAIT_MS = 10000
_CREATE = ("CREATE TABLE IF NOT EXISTS schema_migrations("
           "version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL)")
# Statements that would end our transaction early and break atomicity.
_TXN_CTL = re.compile(
    r"(?:\s|--[^\n]*(?:\n|$)|/\*.*?\*/)*(?:begin|commit|end|rollback\b(?!\s+to\b))\b",
    re.I | re.S)

_M = namedtuple("_M", "version name up down checksum")


class MigrationError(Exception):
    def __init__(self, message="", version=None):
        super().__init__(message)
        self.version = version


# ---------------------------------------------------------------- validation
def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _stmts(x, allow_empty):
    return (isinstance(x, list) and (allow_empty or x)
            and all(isinstance(s, str) and s.strip() for s in x))


def _validate(migrations, target, need_target, on_step):
    if not isinstance(migrations, list):
        raise ValueError("migrations must be a list")
    out, last = [], 0
    for m in migrations:
        if not isinstance(m, dict):
            raise ValueError("migration must be a dict")
        v, name, up, down = (m.get(k) for k in ("version", "name", "up", "down"))
        if not _is_int(v) or v <= 0:
            raise ValueError("version must be an int > 0")
        if v <= last:
            raise ValueError("versions must be strictly ascending")
        last = v
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be a non-empty str")
        if not _stmts(up, False):
            raise ValueError("up must be a non-empty list of non-blank str")
        if not _stmts(down, True):
            raise ValueError("down must be a list of non-blank str")
        try:
            digest = hashlib.sha256("\n".join(up).encode("utf-8")).hexdigest()
        except UnicodeEncodeError as e:
            raise ValueError("up is not encodable as UTF-8") from e
        out.append(_M(v, name, tuple(up), tuple(down), digest))
    if target is None:
        if need_target:
            raise ValueError("target is required")
    elif not _is_int(target) or (target != 0 and target not in {m.version for m in out}):
        raise ValueError("target must be 0 or a version in migrations")
    if on_step is not None and not callable(on_step):
        raise ValueError("on_step must be callable or None")
    return out


# ------------------------------------------------------------ connection state
@contextmanager
def _session(conn):
    """Own the connection for one call; restore caller's settings on exit."""
    if conn.in_transaction:
        conn.commit()  # caller's pending work is kept, never discarded (R7)
    iso, text = conn.isolation_level, conn.text_factory
    wait = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    conn.isolation_level = None  # we issue BEGIN/COMMIT ourselves
    conn.text_factory = str
    try:
        conn.execute("PRAGMA busy_timeout = %d" % max(int(wait), _WAIT_MS))
        yield
    finally:
        try:
            if conn.in_transaction:
                conn.rollback()
        except sqlite3.Error:
            pass
        try:
            conn.execute("PRAGMA busy_timeout = %d" % int(wait))
        except sqlite3.Error:
            pass
        conn.text_factory = text
        conn.isolation_level = iso


@contextmanager
def _wrap(version, what):
    try:
        yield
    except (sqlite3.Error, sqlite3.Warning) as e:
        raise MigrationError("%s failed (migration %s): %s" % (what, version, e),
                             version) from e


def _q(conn, sql, args=()):
    cur = conn.cursor()
    cur.row_factory = None
    try:
        return cur.execute(sql, args).fetchall()
    finally:
        cur.close()


# --------------------------------------------------------------------- history
def _history(conn, version=None):
    """{version: checksum} of schema_migrations; {} if the table is absent."""
    with _wrap(version, "reading history"):
        if not _q(conn, "SELECT 1 FROM sqlite_master WHERE type='table' "
                        "AND name='schema_migrations' COLLATE NOCASE"):
            return {}
        cols = {r[1].lower() for r in _q(conn, "PRAGMA table_info(schema_migrations)")}
        if cols != {"version", "name", "checksum"}:
            raise MigrationError("schema_migrations has an unexpected shape", version)
        return {r[0]: r[1] for r in
                _q(conn, "SELECT version, checksum FROM schema_migrations")}


def _checked_history(conn, by_v, version=None):
    """History, refused (E1) unless every row matches the supplied list."""
    hist = _history(conn, version)
    for v in sorted(hist):
        if v not in by_v:
            raise MigrationError("recorded migration %s is not in the supplied list" % v, v)
        if hist[v] != by_v[v].checksum:
            raise MigrationError("migration %s was edited after it was applied" % v, v)
    return hist


# ------------------------------------------------------------- one transaction
def _exec(conn, v, sql):
    if _TXN_CTL.match(sql):
        raise MigrationError("transaction control in migration %s refused" % v, v)
    with _wrap(v, "statement"):
        conn.execute(sql).close()
    _still_open(conn, v)


def _still_open(conn, v):
    if not conn.in_transaction:
        raise MigrationError("migration %s ended its own transaction" % v, v)


def _run(conn, m, by_v, on_step, forward):
    """Apply (forward) or undo one migration atomically. False if stale/skipped."""
    v = m.version
    with _wrap(v, "BEGIN"):
        conn.execute("BEGIN IMMEDIATE")
    try:
        before = _checked_history(conn, by_v, v)  # re-read under the write lock (E3)
        if (v in before) == forward:
            conn.rollback()
            return False
        for i, sql in enumerate(m.up if forward else m.down):
            _exec(conn, v, sql)
            if on_step is not None:
                on_step(v, i)  # unwrapped on purpose
                _still_open(conn, v)
        if _history(conn, v) != before:
            raise MigrationError("migration %s altered schema_migrations" % v, v)
        with _wrap(v, "history update"):
            if forward:
                conn.execute(_CREATE).close()
                conn.execute("INSERT INTO schema_migrations(version, name, checksum) "
                             "VALUES (?, ?, ?)", (v, m.name, m.checksum)).close()
            else:
                conn.execute("DELETE FROM schema_migrations WHERE version = ?", (v,)).close()
        with _wrap(v, "COMMIT"):
            conn.execute("COMMIT")
        return True
    except BaseException:
        try:
            if conn.in_transaction:
                conn.rollback()
        except sqlite3.Error:
            pass
        raise


# ---------------------------------------------------------------------- public
def migrate(conn, migrations, target=None, on_step=None, dry_run=False):
    ms = _validate(migrations, target, False, on_step)
    limit = target if target is not None else (ms[-1].version if ms else 0)
    by_v = {m.version: m for m in ms}
    with _session(conn):
        hist = _checked_history(conn, by_v)
        todo = [m for m in ms if m.version <= limit and m.version not in hist]
        if dry_run:
            return [m.version for m in todo]
        applied = []
        for m in todo:
            if _run(conn, m, by_v, on_step, True):
                applied.append(m.version)
        return applied


def rollback(conn, migrations, target, on_step=None):
    ms = _validate(migrations, target, True, on_step)
    by_v = {m.version: m for m in ms}
    with _session(conn):
        hist = _checked_history(conn, by_v)
        todo = sorted((v for v in hist if v > target), reverse=True)
        for v in todo:  # refuse up front: nothing is undone if any step is irreversible
            if not by_v[v].down:
                raise MigrationError("migration %s has no down statements" % v, v)
        undone = []
        for v in todo:
            if _run(conn, by_v[v], by_v, on_step, False):
                undone.append(v)
        return undone
