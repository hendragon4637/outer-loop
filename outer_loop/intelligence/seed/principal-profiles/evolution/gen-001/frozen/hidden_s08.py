"""FROZEN acceptance tests for S-software_engineering-08 (background jobs, restart recovery). Author: test_author role.
Run with cwd = the arm directory containing jobs.py. One check per class (G_*)."""
import os
import tempfile
import threading
import unittest

from jobs import JobQueue


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "q.sqlite3")
        self.clock = Clock()

    def q(self, lease=30):
        return JobQueue(self.path, clock=self.clock, lease_seconds=lease)


class G_enqueue(Base):
    def test_enqueue_is_idempotent_in_every_state(self):
        q = self.q()
        self.assertTrue(q.enqueue("a", "p1"))
        self.assertFalse(q.enqueue("a", "other"))
        q.claim("w")
        self.assertFalse(q.enqueue("a", "p1"))
        q.complete("a", "w")
        self.assertFalse(q.enqueue("a", "p1"))
        self.assertEqual(q.status("a"), "done")
        self.assertEqual(q.status("nope"), "unknown")
        self.assertEqual(q.effects(), ["a"])


class G_claim_lease(Base):
    def test_fifo_and_lease_blocks_other_workers_until_expiry(self):
        q = self.q()
        for i in ("a", "b", "c"):
            q.enqueue(i, "p-" + i)
        j = q.claim("w1")
        self.assertEqual((j["id"], j["payload"], j["attempt"]), ("a", "p-a", 1))
        self.assertEqual(q.claim("w2")["id"], "b")
        self.assertEqual(q.claim("w3")["id"], "c")
        self.assertIsNone(q.claim("w4"))
        self.clock.t += 29.9
        self.assertIsNone(q.claim("w4"))
        self.clock.t += 0.1  # exactly the deadline counts as expired
        r = q.claim("w4")
        self.assertEqual((r["id"], r["attempt"]), ("a", 2))
        self.assertEqual(q.status("a"), "running")

    def test_empty_queue_returns_none(self):
        self.assertIsNone(self.q().claim("w"))


class G_restart_recovery(Base):
    def test_new_instance_reclaims_abandoned_job_once(self):
        q1 = self.q()
        q1.enqueue("a", "p")
        self.assertEqual(q1.claim("crashing")["attempt"], 1)
        del q1  # process dies without completing
        q2 = self.q()
        self.assertEqual(q2.status("a"), "running")
        self.assertIsNone(q2.claim("fresh"))
        self.clock.t += 31
        j = q2.claim("fresh")
        self.assertEqual((j["id"], j["attempt"]), ("a", 2))
        self.assertTrue(q2.complete("a", "fresh"))
        self.assertEqual(self.q().effects(), ["a"])

    def test_effects_and_state_survive_restart(self):
        q1 = self.q()
        for i in ("a", "b"):
            q1.enqueue(i, "p")
        q1.claim("w")
        q1.complete("a", "w")
        q2 = self.q()
        self.assertEqual(q2.effects(), ["a"])
        self.assertEqual((q2.status("a"), q2.status("b")), ("done", "queued"))


class G_zombie_fencing(Base):
    def test_old_worker_cannot_complete_after_reclaim(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("zombie")
        self.clock.t += 31
        self.assertEqual(q.claim("healthy")["attempt"], 2)
        self.assertFalse(q.complete("a", "zombie"))
        self.assertEqual(q.effects(), [])
        self.assertTrue(q.complete("a", "healthy"))
        self.assertFalse(q.complete("a", "zombie"))
        self.assertFalse(q.complete("a", "healthy"))
        self.assertEqual(q.effects(), ["a"])

    def test_expired_but_unreclaimed_lease_may_complete_and_wrong_worker_may_not(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.assertFalse(q.complete("a", "someone-else"))
        self.clock.t += 100
        self.assertTrue(q.complete("a", "w"))
        self.assertFalse(q.complete("unknown", "w"))


class G_done_not_rerun(Base):
    def test_done_job_is_never_claimed_again(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        q.complete("a", "w")
        self.clock.t += 10_000
        self.assertIsNone(q.claim("w2"))
        self.assertIsNone(self.q().claim("w3"))
        self.assertEqual(q.effects(), ["a"])


class G_concurrent_claims(Base):
    def test_each_job_held_by_exactly_one_worker(self):
        q0 = self.q(lease=10_000)
        n = 40
        for i in range(n):
            q0.enqueue(f"j{i:02d}", "p")
        got, lock = [], threading.Lock()

        def run(name):
            q = self.q(lease=10_000)  # own instance, same file
            while True:
                j = q.claim(name)
                if j is None:
                    return
                with lock:
                    got.append(j["id"])

        ts = [threading.Thread(target=run, args=(f"w{k}",)) for k in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(got), [f"j{i:02d}" for i in range(n)])
        self.assertEqual(len(got), len(set(got)))


if __name__ == "__main__":
    unittest.main()
