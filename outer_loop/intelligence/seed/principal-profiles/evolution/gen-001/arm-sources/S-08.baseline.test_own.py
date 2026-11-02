import os
import tempfile
import threading
import unittest

from jobs import JobQueue


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


class Own(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "q.db")
        self.clock = Clock()

    def q(self):
        return JobQueue(self.path, clock=self.clock, lease_seconds=30)

    def test_enqueue_and_claim_in_order(self):
        q = self.q()
        self.assertTrue(q.enqueue("a", "pa"))
        self.assertTrue(q.enqueue("b", "pb"))
        self.assertFalse(q.enqueue("a", "again"))
        j = q.claim("w1")
        self.assertEqual((j["id"], j["attempt"]), ("a", 1))
        self.assertEqual(q.claim("w2")["id"], "b")
        self.assertIsNone(q.claim("w3"))

    def test_complete_records_effect_once(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.assertTrue(q.complete("a", "w"))
        self.assertFalse(q.complete("a", "w"))
        self.assertEqual(q.effects(), ["a"])
        self.assertEqual(q.status("a"), "done")

    def test_lease_expiry_and_reclaim(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w1")
        self.clock.t += 10
        self.assertIsNone(q.claim("w2"))
        self.clock.t += 21
        self.assertEqual(q.claim("w2")["attempt"], 2)

    def test_restart_recovers_job(self):
        q1 = self.q()
        q1.enqueue("a", "p")
        q1.claim("w1")
        q2 = self.q()  # simulated restart
        self.clock.t += 31
        j = q2.claim("w2")
        self.assertEqual(j["id"], "a")
        self.assertTrue(q2.complete("a", "w2"))
        self.assertEqual(q2.effects(), ["a"])

    def test_old_worker_cannot_complete_after_reclaim(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("old")
        self.clock.t += 31
        q.claim("new")
        self.assertFalse(q.complete("a", "old"))
        self.assertTrue(q.complete("a", "new"))
        self.assertEqual(q.effects(), ["a"])

    def test_threads_do_not_share_jobs(self):
        q0 = self.q()
        for i in range(20):
            q0.enqueue(f"j{i}", "p")
        got, lock = [], threading.Lock()

        def run():
            q = self.q()
            while True:
                j = q.claim("w")
                if not j:
                    return
                with lock:
                    got.append(j["id"])

        ts = [threading.Thread(target=run) for _ in range(5)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(got), 20)
        self.assertEqual(len(set(got)), 20)


if __name__ == "__main__":
    unittest.main()
