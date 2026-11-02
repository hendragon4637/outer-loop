"""Durable job queue in one SQLite file. Stdlib only.

State machine of a job:
    queued --claim--> running --complete--> done
    running --fail--> queued (or dead when attempt >= max_attempts)
    running --lease expired, claim--> running (attempt + 1) (or dead when attempt >= max_attempts)

Every mutating call runs in one BEGIN IMMEDIATE transaction on its own connection,
so threads and processes serialise on SQLite's write lock. The clock is read once per
call, after the lock is held. Limits: see requirements-and-assumptions.md (A1 to A6).
"""
import contextlib
import sqlite3
import time

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,  -- enqueue order
    id         TEXT NOT NULL UNIQUE,
    payload    TEXT NOT NULL,
    priority   INTEGER NOT NULL,
    state      TEXT NOT NULL CHECK (state IN ('queued','running','done','dead')),
    worker     TEXT,
    attempt    INTEGER NOT NULL DEFAULT 0,
    deadline   REAL,                               -- lease deadline while running
    not_before REAL NOT NULL DEFAULT 0             -- retry gate while queued
);
CREATE TABLE IF NOT EXISTS effects (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS dead    (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE);
CREATE INDEX IF NOT EXISTS jobs_order ON jobs (priority DESC, seq);
"""

# queued and due, or running and lease expired: one candidate set, one ordering (E3).
_NEXT = (
    "SELECT id, payload, state, attempt FROM jobs "
    "WHERE (state = 'queued' AND not_before <= ?) OR (state = 'running' AND deadline <= ?) "
    "ORDER BY priority DESC, seq ASC LIMIT 1"
)


def _text(value, name):
    if not isinstance(value, str):
        raise TypeError("%s must be str" % name)
    return value


class JobQueue:
    def __init__(self, path, clock=time.time, lease_seconds=30, max_attempts=3):
        self.path = str(path)  # shortcut: ':memory:' unsupported, each call opens its own connection
        self.clock = clock
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        with self._tx() as con:
            for stmt in _SCHEMA.split(";"):
                if stmt.strip():
                    con.execute(stmt)

    @contextlib.contextmanager
    def _tx(self):
        con = sqlite3.connect(self.path, timeout=60, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")
            try:
                yield con
            except BaseException:
                con.execute("ROLLBACK")
                raise
            con.execute("COMMIT")
        finally:
            con.close()

    def _read(self, sql, args=()):
        con = sqlite3.connect(self.path, timeout=60)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def _kill(self, con, job_id):
        con.execute("UPDATE jobs SET state='dead', worker=NULL, deadline=NULL WHERE id=?", (job_id,))
        con.execute("INSERT INTO dead (id) VALUES (?)", (job_id,))

    def enqueue(self, job_id, payload, priority=0):
        _text(job_id, "job_id")
        _text(payload, "payload")
        if not job_id:
            raise ValueError("job_id must not be empty")
        if not isinstance(priority, int) or isinstance(priority, bool):
            raise TypeError("priority must be int")
        with self._tx() as con:
            cur = con.execute(
                "INSERT OR IGNORE INTO jobs (id, payload, priority, state) VALUES (?, ?, ?, 'queued')",
                (job_id, payload, priority),
            )
            return cur.rowcount == 1

    def claim(self, worker):
        _text(worker, "worker")
        with self._tx() as con:
            now = self.clock()
            while True:
                row = con.execute(_NEXT, (now, now)).fetchone()
                if row is None:
                    return None
                job_id, payload, state, attempt = row
                if state == "running" and attempt >= self.max_attempts:
                    self._kill(con, job_id)  # R7: expired and exhausted
                    continue
                con.execute(
                    "UPDATE jobs SET state='running', worker=?, attempt=?, deadline=? WHERE id=?",
                    (worker, attempt + 1, now + self.lease_seconds, job_id),
                )
                return {"id": job_id, "payload": payload, "attempt": attempt + 1}

    def heartbeat(self, job_id, worker):
        _text(job_id, "job_id")
        _text(worker, "worker")
        with self._tx() as con:
            now = self.clock()
            cur = con.execute(
                "UPDATE jobs SET deadline=? WHERE id=? AND state='running' AND worker=? AND deadline > ?",
                (now + self.lease_seconds, job_id, worker, now),
            )
            return cur.rowcount == 1

    def complete(self, job_id, worker):
        _text(job_id, "job_id")
        _text(worker, "worker")
        with self._tx() as con:
            cur = con.execute(
                "UPDATE jobs SET state='done', worker=NULL, deadline=NULL "
                "WHERE id=? AND state='running' AND worker=?",
                (job_id, worker),
            )
            if cur.rowcount != 1:
                return False
            con.execute("INSERT INTO effects (id) VALUES (?)", (job_id,))
            return True

    def fail(self, job_id, worker, retry_after=0):
        _text(job_id, "job_id")
        _text(worker, "worker")
        with self._tx() as con:
            now = self.clock()
            row = con.execute(
                "SELECT attempt FROM jobs WHERE id=? AND state='running' AND worker=?",
                (job_id, worker),
            ).fetchone()
            if row is None:
                return False
            if row[0] >= self.max_attempts:
                self._kill(con, job_id)
            else:
                con.execute(
                    "UPDATE jobs SET state='queued', worker=NULL, deadline=NULL, not_before=? WHERE id=?",
                    (now + retry_after, job_id),
                )
            return True

    def status(self, job_id):
        rows = self._read("SELECT state FROM jobs WHERE id=?", (job_id,))
        return rows[0][0] if rows else "unknown"

    def effects(self):
        return [r[0] for r in self._read("SELECT id FROM effects ORDER BY seq")]

    def dead_letters(self):
        return [r[0] for r in self._read("SELECT id FROM dead ORDER BY seq")]
