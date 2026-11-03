"""Durable job queue in one SQLite file. Stdlib only.

Every operation is one BEGIN IMMEDIATE transaction, so state change and effect
commit are atomic and cross-thread/process claims are serialized by SQLite.
"""
import sqlite3
import threading
import time

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(
  seq INTEGER PRIMARY KEY AUTOINCREMENT,   -- enqueue order
  id TEXT NOT NULL UNIQUE,
  payload TEXT NOT NULL,
  priority INTEGER NOT NULL,
  state TEXT NOT NULL,                     -- queued | running | done | dead
  attempt INTEGER NOT NULL DEFAULT 0,
  worker TEXT,
  deadline REAL,                           -- lease deadline while running
  not_before REAL NOT NULL DEFAULT 0       -- retry time while queued
);
CREATE INDEX IF NOT EXISTS jobs_order ON jobs(priority DESC, seq);
CREATE TABLE IF NOT EXISTS effects(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS dead(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE);
"""


class JobQueue:
    def __init__(self, path, clock=time.time, lease_seconds=30, max_attempts=3):
        self.clock = clock
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self._lock = threading.Lock()  # one instance may be shared by threads
        self._db = sqlite3.connect(str(path), timeout=60, isolation_level=None,
                                   check_same_thread=False)
        self._db.execute("PRAGMA synchronous=FULL")
        with self._tx() as db:
            for stmt in _SCHEMA.split(";"):
                if stmt.strip():
                    db.execute(stmt)

    def close(self):
        self._db.close()

    def _tx(self, write=True):
        return _Tx(self, write)

    # -- public API -------------------------------------------------------
    def enqueue(self, job_id, payload, priority=0):
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("job_id must be a non-empty str")
        with self._tx() as db:
            cur = db.execute(
                "INSERT OR IGNORE INTO jobs(id,payload,priority,state) VALUES(?,?,?, 'queued')",
                (job_id, payload, int(priority)))
            return cur.rowcount == 1

    def claim(self, worker):
        with self._tx() as db:
            now = self.clock()
            while True:
                row = db.execute(
                    "SELECT id,payload,attempt,state FROM jobs WHERE "
                    "(state='queued' AND not_before<=?) OR (state='running' AND deadline<=?) "
                    "ORDER BY priority DESC, seq LIMIT 1", (now, now)).fetchone()
                if row is None:
                    return None
                jid, payload, attempt, state = row
                if state == "running" and attempt >= self.max_attempts:
                    self._kill(db, jid)  # R7: expired and exhausted
                    continue
                db.execute("UPDATE jobs SET state='running', worker=?, attempt=?, deadline=? WHERE id=?",
                           (worker, attempt + 1, now + self.lease_seconds, jid))
                return {"id": jid, "payload": payload, "attempt": attempt + 1}

    def heartbeat(self, job_id, worker):
        with self._tx() as db:
            now = self.clock()
            cur = db.execute(
                "UPDATE jobs SET deadline=? WHERE id=? AND state='running' AND worker=? AND deadline>?",
                (now + self.lease_seconds, job_id, worker, now))
            return cur.rowcount == 1

    def complete(self, job_id, worker):
        with self._tx() as db:
            if not self._held(db, job_id, worker):
                return False
            db.execute("UPDATE jobs SET state='done', worker=NULL, deadline=NULL WHERE id=?", (job_id,))
            db.execute("INSERT INTO effects(id) VALUES(?)", (job_id,))
            return True

    def fail(self, job_id, worker, retry_after=0):
        with self._tx() as db:
            row = self._held(db, job_id, worker)
            if not row:
                return False
            if row[0] >= self.max_attempts:
                self._kill(db, job_id)
            else:
                db.execute("UPDATE jobs SET state='queued', worker=NULL, deadline=NULL, not_before=? WHERE id=?",
                           (self.clock() + retry_after, job_id))
            return True

    def status(self, job_id):
        with self._tx(write=False) as db:
            row = db.execute("SELECT state FROM jobs WHERE id=?", (job_id,)).fetchone()
            return row[0] if row else "unknown"

    def effects(self):
        with self._tx(write=False) as db:
            return [r[0] for r in db.execute("SELECT id FROM effects ORDER BY seq")]

    def dead_letters(self):
        with self._tx(write=False) as db:
            return [r[0] for r in db.execute("SELECT id FROM dead ORDER BY seq")]

    # -- helpers ----------------------------------------------------------
    @staticmethod
    def _held(db, job_id, worker):
        """(attempt,) if job is leased to worker (expired-but-not-re-leased counts), else None."""
        return db.execute("SELECT attempt FROM jobs WHERE id=? AND state='running' AND worker=?",
                          (job_id, worker)).fetchone()

    @staticmethod
    def _kill(db, job_id):
        db.execute("UPDATE jobs SET state='dead', worker=NULL, deadline=NULL WHERE id=?", (job_id,))
        db.execute("INSERT INTO dead(id) VALUES(?)", (job_id,))


class _Tx:
    def __init__(self, q, write=True):
        self.q, self.write = q, write

    def __enter__(self):
        self.q._lock.acquire()
        try:
            self.q._db.execute("BEGIN IMMEDIATE" if self.write else "BEGIN")
        except BaseException:
            self.q._lock.release()
            raise
        return self.q._db

    def __exit__(self, et, ev, tb):
        try:
            self.q._db.execute("ROLLBACK" if et else "COMMIT")
        finally:
            self.q._lock.release()
        return False
