import multiprocessing
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

from jobs import JobQueue


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "q.db")
        self.clk = Clock()
        self.q = self.mk()

    def tearDown(self):
        self.q.close()
        self.dir.cleanup()

    def mk(self, **kw):
        kw.setdefault("clock", self.clk)
        kw.setdefault("lease_seconds", 30)
        kw.setdefault("max_attempts", 3)
        return JobQueue(self.path, **kw)


class TestCore(Base):
    def test_r1_enqueue_idempotent_any_state(self):
        self.assertTrue(self.q.enqueue("a", "p1"))
        self.assertFalse(self.q.enqueue("a", "other", priority=9))
        c = self.q.claim("w")
        self.assertEqual(c, {"id": "a", "payload": "p1", "attempt": 1})
        self.assertFalse(self.q.enqueue("a", "x"))
        self.q.complete("a", "w")
        self.assertFalse(self.q.enqueue("a", "x"))
        self.assertEqual(self.q.status("a"), "done")

    def test_r2_claim_lease_and_expiry(self):
        self.q.enqueue("a", "1")
        self.q.enqueue("b", "2")
        self.assertEqual(self.q.claim("w1")["id"], "a")
        self.assertEqual(self.q.claim("w2")["id"], "b")
        self.assertIsNone(self.q.claim("w3"))
        self.clk.t += 29.9
        self.assertIsNone(self.q.claim("w3"))
        self.clk.t += 0.1  # exactly deadline => expired
        c = self.q.claim("w3")
        self.assertEqual((c["id"], c["attempt"]), ("a", 2))
        self.assertEqual(self.q.status("unknown-id"), "unknown")

    def test_r3_complete(self):
        self.q.enqueue("a", "1")
        self.assertFalse(self.q.complete("a", "w"))  # queued
        self.q.claim("w")
        self.assertFalse(self.q.complete("a", "other"))
        self.clk.t += 500  # expired, nobody re-claimed
        self.assertTrue(self.q.complete("a", "w"))
        self.assertEqual(self.q.effects(), ["a"])
        self.assertFalse(self.q.complete("a", "w"))
        self.assertEqual(self.q.effects(), ["a"])

    def test_effects_commit_order(self):
        for j in "abc":
            self.q.enqueue(j, j)
        for j in "abc":
            self.q.claim("w")
        for j in "cab":
            self.assertTrue(self.q.complete(j, "w"))
        self.assertEqual(self.q.effects(), ["c", "a", "b"])

    def test_r6_fail_retry_and_dead(self):
        self.q.enqueue("a", "1")
        self.q.claim("w")
        self.assertTrue(self.q.fail("a", "w", retry_after=10))
        self.assertEqual(self.q.status("a"), "queued")
        self.assertIsNone(self.q.claim("w"))
        self.clk.t += 10
        self.assertEqual(self.q.claim("w")["attempt"], 2)
        self.assertTrue(self.q.fail("a", "w"))
        self.assertEqual(self.q.claim("w")["attempt"], 3)
        self.assertTrue(self.q.fail("a", "w"))  # attempt 3 >= max -> dead
        self.assertEqual(self.q.status("a"), "dead")
        self.assertIsNone(self.q.claim("w"))
        self.assertEqual(self.q.dead_letters(), ["a"])
        self.assertEqual(self.q.effects(), [])

    def test_fail_expired_unreclaimed_counts_and_foreign_refused(self):
        self.q.enqueue("a", "1")
        self.q.claim("w")
        self.assertFalse(self.q.fail("a", "x"))
        self.clk.t += 99
        self.assertTrue(self.q.fail("a", "w"))

    def test_r7_expiry_exhaustion(self):
        self.q.enqueue("a", "1")
        self.q.enqueue("b", "2")
        for i in range(3):
            self.assertEqual(self.q.claim("w")["id"], "a")
            self.clk.t += 30
        self.assertEqual(self.q.status("a"), "running")  # status never mutates
        self.assertEqual(self.q.status("a"), "running")
        c = self.q.claim("w")
        self.assertEqual(c["id"], "b")
        self.assertEqual(self.q.status("a"), "dead")
        self.assertEqual(self.q.dead_letters(), ["a"])
        self.assertFalse(self.q.complete("a", "w"))

    def test_r7_claim_none_when_only_exhausted(self):
        self.q.enqueue("a", "1")
        for i in range(3):
            self.q.claim("w")
            self.clk.t += 30
        self.assertIsNone(self.q.claim("w"))
        self.assertEqual(self.q.dead_letters(), ["a"])

    def test_r8_heartbeat(self):
        self.q.enqueue("a", "1")
        self.q.claim("w")
        self.clk.t += 20
        self.assertFalse(self.q.heartbeat("a", "other"))
        self.assertTrue(self.q.heartbeat("a", "w"))  # deadline -> t+30
        self.clk.t += 29
        self.assertIsNone(self.q.claim("x"))
        self.assertTrue(self.q.heartbeat("a", "w"))
        self.clk.t += 30  # expired, un-reclaimed: cannot revive
        self.assertFalse(self.q.heartbeat("a", "w"))
        self.assertEqual(self.q.claim("x")["attempt"], 2)  # heartbeat changed nothing


class TestRestart(Base):
    def test_r4_new_instance_sees_state(self):
        self.q.enqueue("a", "1", priority=5)
        self.q.enqueue("b", "2")
        self.q.enqueue("c", "3")
        self.q.claim("w")  # a
        self.q.fail("a", "w", retry_after=100)
        self.q.claim("w")  # b
        self.q.complete("b", "w")
        self.q.close()
        q2 = self.mk()
        self.assertEqual(q2.status("a"), "queued")
        self.assertEqual(q2.effects(), ["b"])
        self.assertEqual(q2.claim("w2")["id"], "c")  # a's retry time persisted
        self.clk.t += 100
        c = q2.claim("w2")
        self.assertEqual((c["id"], c["attempt"]), ("a", 2))

    def test_leased_never_completed_recovers_no_duplicate_effect(self):
        self.q.enqueue("a", "1")
        self.q.claim("dead-worker")  # worker "crashes" here
        q2 = self.mk()
        self.assertIsNone(q2.claim("new"))
        self.clk.t += 30
        c = q2.claim("new")
        self.assertEqual(c["attempt"], 2)
        self.assertTrue(q2.complete("a", "new"))
        self.assertFalse(self.q.complete("a", "dead-worker"))  # zombie
        self.assertEqual(q2.effects(), ["a"])
        self.assertIsNone(q2.claim("new"))

    def test_dead_letters_persist(self):
        self.q.enqueue("a", "1")
        for _ in range(3):
            self.q.claim("w")
            self.q.fail("a", "w")
        self.assertEqual(self.mk().dead_letters(), ["a"])

    def test_sigkill_mid_transaction_rolls_back(self):
        # child opens a write tx, mutates, then is SIGKILLed before COMMIT
        self.q.enqueue("a", "1")
        self.q.claim("w")
        self.q.close()
        code = (
            "import sqlite3,os,signal,sys\n"
            "d=sqlite3.connect(sys.argv[1],isolation_level=None)\n"
            "d.execute('BEGIN IMMEDIATE')\n"
            "d.execute(\"UPDATE jobs SET state='done'\")\n"
            "d.execute(\"INSERT INTO effects(id) VALUES('a')\")\n"
            "os.kill(os.getpid(),signal.SIGKILL)\n")
        p = subprocess.run([sys.executable, "-c", code, self.path])
        self.assertEqual(p.returncode, -signal.SIGKILL)
        q2 = self.mk()
        self.assertEqual(q2.status("a"), "running")
        self.assertEqual(q2.effects(), [])  # half-done effect not visible
        self.assertTrue(q2.complete("a", "w"))


def _proc_worker(path, name, n, out):
    q = JobQueue(path, lease_seconds=3600)
    got = []
    while True:
        c = q.claim(name)
        if c is None:
            break
        got.append(c["id"])
        assert q.complete(c["id"], name)
    out.put(got)


class TestConcurrency(Base):
    N = 60

    def _fill(self):
        for i in range(self.N):
            self.q.enqueue("j%03d" % i, "p")

    def test_threads_own_queue_each(self):
        self._fill()
        got, lock = [], threading.Lock()

        def run(name):
            q = self.mk(clock=__import__("time").time, lease_seconds=3600)
            while (c := q.claim(name)):
                with lock:
                    got.append(c["id"])
                self.assertTrue(q.complete(c["id"], name))
        ts = [threading.Thread(target=run, args=("t%d" % i,)) for i in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(got), sorted(set(got)))
        self.assertEqual(len(got), self.N)
        self.assertEqual(sorted(self.q.effects()), sorted(got))

    def test_processes(self):
        self._fill()
        out = multiprocessing.Queue()
        ps = [multiprocessing.Process(target=_proc_worker, args=(self.path, "p%d" % i, self.N, out))
              for i in range(4)]
        [p.start() for p in ps]
        res = [out.get(timeout=120) for _ in ps]
        [p.join() for p in ps]
        allj = [j for r in res for j in r]
        self.assertEqual(len(allj), self.N)
        self.assertEqual(len(set(allj)), self.N)
        self.assertEqual(len(self.q.effects()), self.N)
        self.assertEqual(len(set(self.q.effects())), self.N)


class TestEvents(Base):
    def test_e1_leases_prevent_what_sqlite_durability_alone_does_not(self):
        # Claim under test: "after restart just re-run; durability => no duplicate effects".
        # Counter-experiment: durable store alone, no lease. Two workers read the same
        # durable 'queued' row and both perform the external effect.
        self.q.enqueue("a", "1")
        side_effects = []
        for _worker in ("w1", "w2"):  # naive: read durable 'queued' rows, run them
            rows = sqlite3.connect(self.path).execute("SELECT id FROM jobs WHERE state='queued'")
            side_effects += [r[0] for r in rows]
        self.assertEqual(side_effects, ["a", "a"])  # duplicate effect despite durability
        # With leases: second worker gets nothing while first is live.
        self.assertIsNotNone(self.q.claim("w1"))
        self.assertIsNone(self.q.claim("w2"))

    def test_e2_stale_actor_refused(self):
        self.q.enqueue("a", "1")
        self.q.claim("old")
        self.clk.t += 30
        self.q.claim("new")  # re-lease
        for call in (lambda: self.q.complete("a", "old"), lambda: self.q.fail("a", "old"),
                     lambda: self.q.heartbeat("a", "old")):
            self.assertFalse(call())
        self.assertEqual(self.q.status("a"), "running")
        self.assertEqual(self.q.effects(), [])
        self.assertTrue(self.q.heartbeat("a", "new"))
        self.assertTrue(self.q.complete("a", "new"))
        for w in ("old", "new"):  # done: nobody may act
            self.assertFalse(self.q.complete("a", w))
            self.assertFalse(self.q.fail("a", w))
            self.assertFalse(self.q.heartbeat("a", w))
        self.assertEqual(self.q.effects(), ["a"])

    def test_e2_dead_untouchable(self):
        self.q.enqueue("a", "1")
        for _ in range(3):
            self.q.claim("w")
            self.q.fail("a", "w")
        for w in ("w", "x"):
            self.assertFalse(self.q.complete("a", w))
            self.assertFalse(self.q.fail("a", w))
            self.assertFalse(self.q.heartbeat("a", w))
        self.assertEqual(self.q.dead_letters(), ["a"])
        self.assertEqual(self.q.effects(), [])

    def test_e2_same_worker_name_after_relase(self):
        # re-lease to the same name: the new lease is the current one
        self.q.enqueue("a", "1")
        self.q.claim("w")
        self.clk.t += 30
        self.assertEqual(self.q.claim("w")["attempt"], 2)
        self.assertTrue(self.q.complete("a", "w"))

    def test_e3_priority_order(self):
        self.q.enqueue("lo1", "x", 0)
        self.q.enqueue("hi1", "x", 5)
        self.q.enqueue("lo2", "x", 0)
        self.q.enqueue("hi2", "x", 5)
        self.q.enqueue("neg", "x", -1)
        order = [self.q.claim("w")["id"] for _ in range(5)]
        self.assertEqual(order, ["hi1", "hi2", "lo1", "lo2", "neg"])

    def test_e3_retry_keeps_priority_and_position(self):
        self.q.enqueue("a", "x", 1)
        self.q.enqueue("b", "x", 1)
        self.q.enqueue("c", "x", 2)
        self.assertEqual(self.q.claim("w")["id"], "c")
        self.assertEqual(self.q.claim("w")["id"], "a")
        self.q.fail("a", "w")  # back to queued, keeps position before b
        self.q.fail("c", "w")
        self.assertEqual([self.q.claim("w")["id"] for _ in range(3)], ["c", "a", "b"])

    def test_e3_expiry_releases_by_priority_and_retry_skip(self):
        self.q.enqueue("a", "x", 0)
        self.q.enqueue("b", "x", 9)
        self.assertEqual(self.q.claim("w")["id"], "b")
        self.q.fail("b", "w", retry_after=100)  # high prio, not ready: skipped, not waited for
        self.assertEqual(self.q.claim("w")["id"], "a")
        self.clk.t += 30  # a expired; b still waiting
        self.assertEqual(self.q.claim("w")["id"], "a")
        self.clk.t += 70
        # b ready again (t>=retry) and a's lease expired: priority 9 wins
        self.assertEqual(self.q.claim("w")["id"], "b")

    def test_e3_priority_durable(self):
        self.q.enqueue("a", "x", 0)
        self.q.enqueue("b", "x", 3)
        self.q.close()
        self.assertEqual(self.mk().claim("w")["id"], "b")

    def test_e3_exhausted_expired_high_prio_skipped_to_next(self):
        q = self.mk(max_attempts=1)
        q.enqueue("hi", "x", 9)
        q.enqueue("lo", "x", 0)
        self.assertEqual(q.claim("w")["id"], "hi")
        self.clk.t += 30
        self.assertEqual(q.claim("w")["id"], "lo")
        self.assertEqual(q.dead_letters(), ["hi"])


if __name__ == "__main__":
    unittest.main()
