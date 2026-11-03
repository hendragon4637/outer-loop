import hashlib
import sqlite3


class MigrationError(Exception):
    def __init__(self, message, version=None):
        super().__init__(message)
        self.version = version


def _checksum(m):
    return hashlib.sha256("\n".join(m["up"]).encode()).hexdigest()


def _validate(migs):
    if type(migs) is not list:
        raise ValueError("migrations")
    last = 0
    for m in migs:
        if type(m) is not dict or type(m.get("version")) is not int or m["version"] <= last:
            raise ValueError("version")
        last = m["version"]
        if not isinstance(m.get("name"), str) or not m["name"]:
            raise ValueError("name")
        for k, need in (("up", True), ("down", False)):
            v = m.get(k)
            if type(v) is not list or (need and not v) or not all(isinstance(s, str) and s.strip() for s in v):
                raise ValueError(k)


def _target(migs, target, default):
    if target is None:
        return default
    if type(target) is not int or (target != 0 and target not in {m["version"] for m in migs}):
        raise ValueError("target")
    return target


def _applied(conn):
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone():
        return {}
    return {v: c for v, c in conn.execute("SELECT version, checksum FROM schema_migrations")}


def _check(applied, migs):
    by = {m["version"]: m for m in migs}
    for v, c in sorted(applied.items()):
        if v not in by:
            raise MigrationError(f"applied version {v} is unknown", v)
        if by[v]["up"] and c != _checksum(by[v]):
            raise MigrationError(f"checksum drift in version {v}", v)


class _Tx:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.iso = self.conn.isolation_level
        self.conn.isolation_level = None
        self.conn.execute("PRAGMA busy_timeout=10000")
        self.conn.execute("BEGIN IMMEDIATE")
        return self

    def __exit__(self, et, ev, tb):
        try:
            if et is None:
                self.conn.execute("COMMIT")
            elif self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
        finally:
            self.conn.isolation_level = self.iso
        return False


def migrate(conn, migrations, target=None, on_step=None, dry_run=False):
    _validate(migrations)
    top = _target(migrations, target, migrations[-1]["version"] if migrations else 0)
    applied = _applied(conn)
    _check(applied, migrations)
    todo = [m for m in migrations if m["version"] <= top and m["version"] not in applied]
    if dry_run:
        return [m["version"] for m in todo]
    done = []
    for m in todo:
        def finish(m=m):
            conn.execute("INSERT INTO schema_migrations(version, name, checksum) VALUES (?,?,?)", (m["version"], m["name"], _checksum(m)))
        try:
            with _Tx(conn):
                conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT NOT NULL)")
                now = _applied(conn)
                _check(now, migrations)
                if m["version"] in now:
                    continue
                for i, s in enumerate(m["up"]):
                    conn.execute(s)
                    if on_step is not None:
                        on_step(m["version"], i)
                finish()
                done.append(m["version"])
        except sqlite3.Error as e:
            raise MigrationError(f"version {m['version']} failed: {e}", m["version"]) from e
    return done


def rollback(conn, migrations, target, on_step=None):
    _validate(migrations)
    if target is None:
        raise ValueError("target")
    top = _target(migrations, target, 0)
    applied = _applied(conn)
    _check(applied, migrations)
    by = {m["version"]: m for m in migrations}
    undone = []
    for v in sorted((v for v in applied if v > top), reverse=True):
        m = by[v]
        try:
            with _Tx(conn):
                if v not in _applied(conn):
                    continue
                for i, s in enumerate(m["down"]):
                    conn.execute(s)
                    if on_step is not None:
                        on_step(v, i)
                conn.execute("DELETE FROM schema_migrations WHERE version=?", (v,))
                undone.append(v)
        except sqlite3.Error as e:
            raise MigrationError(f"rollback of version {v} failed: {e}", v) from e
    return undone
