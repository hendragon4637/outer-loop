"""Durable job queue on one SQLite file. Leases with a deadline, fenced completion, side effect recorded in the same transaction."""
import sqlite3
import time


class JobQueue:
    def __init__(self, path, clock=time.time, lease_seconds=30):
        self._path = str(path)
        self._clock = clock
        self._lease = lease_seconds
        with self._tx() as c:
            c.execute("CREATE TABLE IF NOT EXISTS jobs(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,"
                      " payload TEXT, state TEXT NOT NULL, worker TEXT, deadline REAL, attempt INTEGER NOT NULL)")
            c.execute("CREATE TABLE IF NOT EXISTS effects(n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL)")

    def _tx(self):
        return _Tx(self._path)

    def enqueue(self, job_id, payload):
        with self._tx() as c:
            cur = c.execute("INSERT OR IGNORE INTO jobs(id, payload, state, attempt) VALUES(?, ?, 'queued', 0)", (job_id, payload))
            return cur.rowcount == 1

    def claim(self, worker):
        with self._tx() as c:
            now = self._clock()
            row = c.execute("SELECT id, payload, attempt FROM jobs WHERE state='queued' OR (state='running' AND deadline <= ?)"
                            " ORDER BY seq LIMIT 1", (now,)).fetchone()
            if row is None:
                return None
            c.execute("UPDATE jobs SET state='running', worker=?, deadline=?, attempt=attempt+1 WHERE id=?",
                      (worker, now + self._lease, row[0]))
            return {"id": row[0], "payload": row[1], "attempt": row[2] + 1}

    def complete(self, job_id, worker):
        with self._tx() as c:
            cur = c.execute("UPDATE jobs SET state='done' WHERE id=? AND state='running' AND worker=?", (job_id, worker))
            if cur.rowcount != 1:
                return False
            c.execute("INSERT INTO effects(id) VALUES(?)", (job_id,))
            return True

    def status(self, job_id):
        with self._tx() as c:
            row = c.execute("SELECT state FROM jobs WHERE id=?", (job_id,)).fetchone()
            return row[0] if row else "unknown"

    def effects(self):
        with self._tx() as c:
            return [r[0] for r in c.execute("SELECT id FROM effects ORDER BY n")]


class _Tx:
    """BEGIN IMMEDIATE transaction: the write lock is taken up front, so claim and complete cannot interleave."""

    def __init__(self, path):
        self._c = sqlite3.connect(path, timeout=30, isolation_level=None)

    def __enter__(self):
        self._c.execute("BEGIN IMMEDIATE")
        return self._c

    def __exit__(self, exc_type, exc, tb):
        try:
            self._c.execute("ROLLBACK" if exc_type else "COMMIT")
        finally:
            self._c.close()
        return False
