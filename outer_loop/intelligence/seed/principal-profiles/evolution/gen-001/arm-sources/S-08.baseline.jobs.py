"""Durable job queue on a SQLite file: leases, fenced completion, effects recorded when a job completes."""
import sqlite3
import time


class JobQueue:
    def __init__(self, path, clock=time.time, lease_seconds=30):
        self.path = str(path)
        self.clock = clock
        self.lease_seconds = lease_seconds
        conn = self._open()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS jobs(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, payload TEXT,"
                     " state TEXT, worker TEXT, lease_until REAL, attempt INTEGER)")
        conn.execute("CREATE TABLE IF NOT EXISTS effects(n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE)")
        conn.execute("COMMIT")
        conn.close()

    def _open(self):
        return sqlite3.connect(self.path, timeout=30, isolation_level=None)

    def enqueue(self, job_id, payload):
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            exists = conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone()
            if exists:
                conn.execute("ROLLBACK")
                return False
            conn.execute("INSERT INTO jobs(id, payload, state, attempt) VALUES(?,?, 'queued', 0)", (job_id, payload))
            conn.execute("COMMIT")
            return True
        finally:
            conn.close()

    def claim(self, worker):
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = self.clock()
            row = conn.execute("SELECT id, payload, attempt FROM jobs WHERE state='queued' OR (state='running' AND lease_until <= ?)"
                               " ORDER BY seq LIMIT 1", (now,)).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            conn.execute("UPDATE jobs SET state='running', worker=?, lease_until=?, attempt=? WHERE id=?",
                         (worker, now + self.lease_seconds, row[2] + 1, row[0]))
            conn.execute("COMMIT")
            return {"id": row[0], "payload": row[1], "attempt": row[2] + 1}
        finally:
            conn.close()

    def complete(self, job_id, worker):
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT state, worker FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row[0] != "running" or row[1] != worker:
                conn.execute("ROLLBACK")
                return False
            conn.execute("UPDATE jobs SET state='done' WHERE id=?", (job_id,))
            conn.execute("INSERT INTO effects(id) VALUES(?)", (job_id,))
            conn.execute("COMMIT")
            return True
        finally:
            conn.close()

    def status(self, job_id):
        conn = self._open()
        try:
            row = conn.execute("SELECT state FROM jobs WHERE id=?", (job_id,)).fetchone()
            return row[0] if row else "unknown"
        finally:
            conn.close()

    def effects(self):
        conn = self._open()
        try:
            return [r[0] for r in conn.execute("SELECT id FROM effects ORDER BY n")]
        finally:
            conn.close()
