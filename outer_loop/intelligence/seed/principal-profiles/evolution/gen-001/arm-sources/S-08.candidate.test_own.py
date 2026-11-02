import os
import tempfile
import threading
import unittest

from jobs import JobQueue


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Own(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "q.sqlite3")
        self.clock = Clock()

    def q(self, lease=30):
        return JobQueue(self.path, clock=self.clock, lease_seconds=lease)

    # R1 idempotent enqueue
    def test_r1_enqueue_twice_returns_false_in_every_state(self):
        q = self.q()
        self.assertTrue(q.enqueue("a", "p"))
        self.assertFalse(q.enqueue("a", "other"))
        q.claim("w")
        self.assertFalse(q.enqueue("a", "p"))
        q.complete("a", "w")
        self.assertFalse(q.enqueue("a", "p"))
        self.assertEqual(q.status("a"), "done")
        self.assertEqual(q.status("zz"), "unknown")

    # R2 claim and lease
    def test_r2_fifo_attempt_one_and_empty_queue(self):
        q = self.q()
        self.assertIsNone(q.claim("w"))
        q.enqueue("a", "pa")
        q.enqueue("b", "pb")
        j = q.claim("w")
        self.assertEqual((j["id"], j["payload"], j["attempt"]), ("a", "pa", 1))
        self.assertEqual(q.claim("w2")["id"], "b")
        self.assertIsNone(q.claim("w3"))

    def test_r2_lease_blocks_until_deadline_then_attempt_increments(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w1")
        self.clock.t += 29.9
        self.assertIsNone(q.claim("w2"))
        self.clock.t += 0.1
        j = q.claim("w2")
        self.assertEqual((j["id"], j["attempt"]), ("a", 2))
        self.assertEqual(q.status("a"), "running")

    # R3 complete
    def test_r3_only_current_lease_holder_completes_and_effect_is_recorded_once(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.assertFalse(q.complete("a", "intruder"))
        self.assertFalse(q.complete("missing", "w"))
        self.assertEqual(q.effects(), [])
        self.assertTrue(q.complete("a", "w"))
        self.assertFalse(q.complete("a", "w"))
        self.assertEqual(q.effects(), ["a"])
        self.assertEqual(q.status("a"), "done")

    def test_r3_expired_unreclaimed_lease_may_still_complete(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.clock.t += 500
        self.assertTrue(q.complete("a", "w"))

    # R4 restart recovery
    def test_r4_new_instance_sees_state_and_reclaims_after_expiry(self):
        q1 = self.q()
        q1.enqueue("a", "p")
        q1.claim("dies")
        del q1
        q2 = self.q()
        self.assertEqual(q2.status("a"), "running")
        self.assertIsNone(q2.claim("fresh"))
        self.clock.t += 31
        self.assertEqual(q2.claim("fresh")["attempt"], 2)
        self.assertTrue(q2.complete("a", "fresh"))
        self.assertEqual(self.q().effects(), ["a"])

    def test_r4_done_job_is_never_claimed_again_even_after_restart(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        q.complete("a", "w")
        self.clock.t += 10_000
        self.assertIsNone(q.claim("w2"))
        self.assertIsNone(self.q().claim("w3"))
        self.assertEqual(self.q().effects(), ["a"])

    # E1 evidence_gap: "after a restart a worker can just re-run what it was doing; no leases needed". Put the claim to the test.
    def test_e1_zombie_worker_cannot_double_complete_after_reclaim(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("zombie")
        self.clock.t += 31
        self.assertEqual(q.claim("healthy")["attempt"], 2)
        self.assertFalse(q.complete("a", "zombie"))
        self.assertTrue(q.complete("a", "healthy"))
        self.assertFalse(q.complete("a", "zombie"))
        self.assertEqual(q.effects(), ["a"])

    def test_e1_claim_reproduction_blind_rerun_duplicates_the_effect(self):
        effects = []                      # a queue with no lease or fencing: restart simply re-runs everything in flight
        in_flight = ["a"]
        effects.append("a")               # the first worker finished the work but died before recording it
        for job in in_flight:             # the restarted worker re-runs it
            effects.append(job)
        self.assertEqual(effects, ["a", "a"])  # duplicate side effect: the claim is false without fencing

    # R5 concurrency
    def test_r5_threads_each_with_own_instance_never_share_a_job(self):
        q0 = self.q(lease=10_000)
        for i in range(30):
            q0.enqueue(f"j{i:02d}", "p")
        got, lock = [], threading.Lock()

        def run(name):
            q = self.q(lease=10_000)
            while True:
                j = q.claim(name)
                if j is None:
                    return
                with lock:
                    got.append(j["id"])

        ts = [threading.Thread(target=run, args=(f"w{k}",)) for k in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(got), [f"j{i:02d}" for i in range(30)])


if __name__ == "__main__":
    unittest.main()
