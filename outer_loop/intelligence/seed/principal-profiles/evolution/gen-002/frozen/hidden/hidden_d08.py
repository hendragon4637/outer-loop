"""FROZEN acceptance tests for D-software_engineering-08-h1 (background jobs v2). Author: test_author role.
Run with cwd = the arm directory containing jobs.py. One check per class (G_*). Time uses integer steps so float rounding never decides a result."""
import os
import tempfile
import threading
import unittest

from jobs import JobQueue


class Clock:
    def __init__(self):
        self.t = 1000

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "q.sqlite3")
        self.clock = Clock()

    def q(self, lease=30, max_attempts=3):
        return JobQueue(self.path, clock=self.clock, lease_seconds=lease, max_attempts=max_attempts)


class G_v1_regression(Base):
    def test_enqueue_idempotent_fifo_lease_exact_expiry_and_zombie_fencing(self):
        q = self.q()
        self.assertTrue(q.enqueue("a", "pa"))
        self.assertFalse(q.enqueue("a", "other"))
        for i in ("b", "c"):
            q.enqueue(i, "p" + i)
        j = q.claim("w1")
        self.assertEqual((j["id"], j["payload"], j["attempt"]), ("a", "pa", 1))
        self.assertFalse(q.enqueue("a", "again"))
        self.assertEqual(q.claim("w2")["id"], "b")
        self.assertEqual(q.claim("w3")["id"], "c")
        self.assertIsNone(q.claim("w4"))
        self.clock.t += 29
        self.assertIsNone(q.claim("w4"))
        self.clock.t += 1  # exactly the deadline counts as expired
        r = q.claim("w4")
        self.assertEqual((r["id"], r["attempt"]), ("a", 2))
        self.assertFalse(q.complete("a", "w1"))  # zombie fenced
        self.assertEqual(q.effects(), [])
        self.assertTrue(q.complete("a", "w4"))
        self.assertFalse(q.complete("a", "w4"))
        self.assertEqual((q.status("a"), q.status("nope"), q.effects()), ("done", "unknown", ["a"]))

    def test_expired_but_unreclaimed_lease_may_complete_and_done_is_never_claimed(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.assertFalse(q.complete("a", "other"))
        self.clock.t += 500
        self.assertTrue(q.complete("a", "w"))
        self.clock.t += 5000
        self.assertIsNone(q.claim("w2"))
        self.assertEqual(self.q().effects(), ["a"])


class G_fail_retry(Base):
    def test_fail_requeues_after_retry_after_with_attempt_counting_on(self):
        q = self.q()
        q.enqueue("a", "p")
        self.assertEqual(q.claim("w")["attempt"], 1)
        self.assertTrue(q.fail("a", "w", retry_after=10))
        self.assertEqual(q.status("a"), "queued")
        self.assertIsNone(q.claim("x"))
        self.clock.t += 9
        self.assertIsNone(q.claim("x"))
        self.clock.t += 1  # exactly clock_at_fail + retry_after is claimable
        j = q.claim("x")
        self.assertEqual((j["id"], j["attempt"]), ("a", 2))
        self.assertEqual(q.effects(), [])

    def test_default_retry_after_is_immediate_and_retry_time_is_measured_from_the_fail_call(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.clock.t += 20  # failing late in the lease
        self.assertTrue(q.fail("a", "w"))
        self.assertEqual(q.claim("x")["attempt"], 2)
        q.fail("a", "x", retry_after=5)
        self.clock.t += 4
        self.assertIsNone(q.claim("y"))
        self.clock.t += 1
        self.assertEqual(q.claim("y")["attempt"], 3)

    def test_only_the_current_holder_may_fail_and_nothing_changes_otherwise(self):
        q = self.q()
        q.enqueue("a", "p")
        self.assertFalse(q.fail("a", "w"))  # queued, never claimed
        self.assertFalse(q.fail("nope", "w"))
        q.claim("w")
        self.assertFalse(q.fail("a", "other"))
        self.assertEqual(q.status("a"), "running")
        self.clock.t += 31
        self.assertEqual(q.claim("w2")["attempt"], 2)
        self.assertFalse(q.fail("a", "w"))  # zombie
        self.assertEqual(q.status("a"), "running")
        self.assertTrue(q.complete("a", "w2"))
        self.assertFalse(q.fail("a", "w2"))  # done

    def test_expired_but_unreclaimed_lease_may_still_fail(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.clock.t += 100
        self.assertTrue(q.fail("a", "w", retry_after=0))
        self.assertEqual(q.claim("x")["attempt"], 2)


class G_dead_letter(Base):
    def test_exhausting_attempts_through_fail_makes_the_job_dead_and_untouchable(self):
        q = self.q(max_attempts=2)
        q.enqueue("a", "p")
        q.claim("w")
        self.assertTrue(q.fail("a", "w"))
        self.assertEqual(q.status("a"), "queued")
        self.assertEqual(q.claim("w")["attempt"], 2)
        self.assertTrue(q.fail("a", "w"))
        self.assertEqual((q.status("a"), q.dead_letters(), q.effects()), ("dead", ["a"], []))
        self.clock.t += 10_000
        self.assertIsNone(q.claim("w"))
        for f in (lambda: q.complete("a", "w"), lambda: q.fail("a", "w"), lambda: q.heartbeat("a", "w"), lambda: q.enqueue("a", "again")):
            self.assertFalse(f())
        self.assertEqual((q.status("a"), q.dead_letters(), q.effects()), ("dead", ["a"], []))

    def test_exhausting_attempts_through_lease_expiry_kills_on_the_next_claim_only(self):
        q = self.q(max_attempts=2)
        q.enqueue("a", "p")
        q.enqueue("b", "p")
        self.assertEqual(q.claim("w1")["id"], "a")
        self.clock.t += 30
        self.assertEqual((q.claim("w2")["id"], q.claim("w3")["id"]), ("a", "b"))  # a attempt 2, b attempt 1
        self.clock.t += 30
        self.assertEqual(q.status("a"), "running")  # status alone never changes state
        self.assertEqual(q.dead_letters(), [])
        j = q.claim("w4")  # a is exhausted: dies; b (attempt 1 -> 2) is re-leased
        self.assertEqual((j["id"], j["attempt"]), ("b", 2))
        self.assertEqual((q.status("a"), q.dead_letters()), ("dead", ["a"]))
        self.assertFalse(q.complete("a", "w2"))
        self.assertEqual(q.effects(), [])

    def test_dead_letters_keep_the_order_in_which_jobs_died(self):
        q = self.q(max_attempts=1)
        for i in ("a", "b", "c"):
            q.enqueue(i, "p")
        for i in ("a", "b", "c"):
            q.claim("w")
        q.fail("c", "w")
        q.fail("a", "w")
        self.clock.t += 30
        self.assertIsNone(q.claim("w"))  # b dies by expiry
        self.assertEqual(q.dead_letters(), ["c", "a", "b"])

    def test_max_attempts_one_means_a_single_lease(self):
        q = self.q(max_attempts=1)
        q.enqueue("a", "p")
        q.claim("w")
        self.assertTrue(q.fail("a", "w", retry_after=100))
        self.assertEqual((q.status("a"), q.dead_letters()), ("dead", ["a"]))

    def test_a_job_that_succeeds_on_its_last_attempt_is_not_dead(self):
        q = self.q(max_attempts=3)
        q.enqueue("a", "p")
        for _ in range(2):
            q.claim("w")
            q.fail("a", "w")
        self.assertEqual(q.claim("w")["attempt"], 3)
        self.assertTrue(q.complete("a", "w"))
        self.assertEqual((q.status("a"), q.dead_letters(), q.effects()), ("done", [], ["a"]))


class G_heartbeat(Base):
    def test_heartbeat_extends_from_now_and_the_new_deadline_is_exact(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.clock.t += 20
        self.assertTrue(q.heartbeat("a", "w"))  # deadline now t0+50
        self.clock.t += 29
        self.assertIsNone(q.claim("x"))  # t0+49
        self.clock.t += 1
        self.assertEqual(q.claim("x")["attempt"], 2)  # t0+50 is expired

    def test_an_expired_lease_cannot_be_revived_even_if_nobody_reclaimed_it(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.clock.t += 30  # exactly the deadline
        self.assertFalse(q.heartbeat("a", "w"))
        self.assertEqual(q.status("a"), "running")
        self.assertEqual(q.claim("x")["attempt"], 2)  # the failed heartbeat must not have extended anything

    def test_expired_unreclaimed_lease_may_complete_but_not_heartbeat(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        self.clock.t += 31
        self.assertFalse(q.heartbeat("a", "w"))
        self.assertTrue(q.complete("a", "w"))

    def test_heartbeat_is_refused_for_everyone_but_the_current_holder_in_every_other_state(self):
        q = self.q(max_attempts=2)
        q.enqueue("a", "p")
        self.assertFalse(q.heartbeat("a", "w"))  # queued
        self.assertFalse(q.heartbeat("nope", "w"))
        q.claim("w")
        self.assertFalse(q.heartbeat("a", "other"))
        self.clock.t += 31
        q.claim("w2")
        self.assertFalse(q.heartbeat("a", "w"))  # replaced
        self.assertTrue(q.heartbeat("a", "w2"))
        self.assertTrue(q.heartbeat("a", "w2"))  # repeated heartbeats keep extending
        q.complete("a", "w2")
        self.assertFalse(q.heartbeat("a", "w2"))  # done

    def test_heartbeat_of_a_failed_job_is_refused(self):
        q = self.q()
        q.enqueue("a", "p")
        q.claim("w")
        q.fail("a", "w", retry_after=50)
        self.assertFalse(q.heartbeat("a", "w"))


class G_priority_late(Base):
    def test_higher_priority_first_fifo_within_priority_negative_below_default(self):
        q = self.q()
        for i, p in (("n1", -1), ("d1", 0), ("h1", 5), ("d2", 0), ("h2", 5), ("m", 2)):
            q.enqueue(i, "p", priority=p)
        self.assertEqual([q.claim("w")["id"] for _ in range(6)], ["h1", "h2", "m", "d1", "d2", "n1"])

    def test_a_retried_job_keeps_priority_and_its_original_position(self):
        q = self.q()
        q.enqueue("a", "p")
        q.enqueue("b", "p")
        q.enqueue("c", "p", priority=5)
        self.assertEqual(q.claim("w0")["id"], "c")
        self.assertEqual(q.claim("w1")["id"], "a")
        q.fail("a", "w1")
        self.assertEqual(q.claim("w2")["id"], "a")  # not b: a keeps its place ahead of b
        q.fail("c", "w0")
        self.assertEqual(q.claim("w3")["id"], "c")  # and c still outranks everyone

    def test_expired_leases_are_re_leased_by_priority_then_original_order(self):
        q = self.q()
        q.enqueue("lo1", "p")
        q.enqueue("hi", "p", priority=9)
        q.enqueue("lo2", "p")
        self.assertEqual(q.claim("w")["id"], "hi")
        self.assertEqual(q.claim("w")["id"], "lo1")
        self.clock.t += 30
        self.assertEqual([q.claim("x")["id"] for _ in range(3)], ["hi", "lo1", "lo2"])

    def test_a_job_whose_retry_time_has_not_arrived_is_skipped_not_waited_for(self):
        q = self.q()
        q.enqueue("a", "p", priority=9)
        q.claim("w")
        q.fail("a", "w", retry_after=100)
        q.enqueue("b", "p", priority=0)
        self.assertEqual(q.claim("x")["id"], "b")
        q.enqueue("c", "p", priority=1)
        self.clock.t += 100
        self.assertEqual([q.claim("y")["id"] for _ in range(2)], ["a", "c"])

    def test_re_enqueue_does_not_change_priority_and_priority_survives_restart(self):
        q = self.q()
        q.enqueue("a", "p", priority=1)
        q.enqueue("b", "p", priority=2)
        self.assertFalse(q.enqueue("a", "p", priority=9))
        q2 = self.q()
        self.assertEqual([q2.claim("w")["id"] for _ in range(2)], ["b", "a"])

    def test_priority_interacts_with_fail_expiry_and_dead_letters_together(self):
        q = self.q(max_attempts=2)
        q.enqueue("low", "p")
        q.enqueue("high", "p", priority=3)
        self.assertEqual(q.claim("w")["id"], "high")
        q.fail("high", "w")
        self.assertEqual(q.claim("w")["id"], "high")  # attempt 2
        self.clock.t += 30
        self.assertEqual(q.claim("w2")["id"], "low")  # high is exhausted and dies; the next claimable one is handed out
        self.assertEqual(q.dead_letters(), ["high"])


class G_restart_v2(Base):
    def test_attempts_retry_times_priorities_and_dead_letters_survive_restart(self):
        q1 = self.q(max_attempts=2)
        q1.enqueue("a", "p", priority=7)
        q1.enqueue("b", "p")
        q1.claim("w")
        q1.fail("a", "w", retry_after=50)
        del q1
        q2 = self.q(max_attempts=2)
        self.assertEqual(q2.claim("w")["id"], "b")  # a still waiting for its retry time
        self.clock.t += 50
        j = q2.claim("w")
        self.assertEqual((j["id"], j["attempt"]), ("a", 2))
        q2.fail("a", "w")
        q3 = self.q(max_attempts=2)
        self.assertEqual((q3.status("a"), q3.dead_letters()), ("dead", ["a"]))
        j = q3.claim("w")  # b's lease (taken at t0) expired meanwhile; a is dead and never handed out
        self.assertEqual((j["id"], j["attempt"]), ("b", 2))
        self.assertIsNone(q3.claim("w"))

    def test_abandoned_lease_is_reclaimed_after_restart_and_effects_do_not_duplicate(self):
        q1 = self.q()
        q1.enqueue("a", "p")
        q1.enqueue("b", "p")
        q1.claim("crash")
        q1.claim("ok")
        q1.complete("b", "ok")
        del q1
        q2 = self.q()
        self.assertEqual((q2.status("a"), q2.status("b")), ("running", "done"))
        self.assertTrue(q2.heartbeat("a", "crash"))  # lease still valid after restart
        self.assertIsNone(q2.claim("fresh"))
        self.clock.t += 30
        self.assertEqual(q2.claim("fresh")["attempt"], 2)
        self.assertTrue(q2.complete("a", "fresh"))
        self.assertEqual(self.q().effects(), ["b", "a"])


class G_concurrency_v2(Base):
    def test_each_job_held_by_one_worker_with_priorities_and_nothing_completes_twice(self):
        q0 = self.q(lease=10_000)
        n = 40
        for i in range(n):
            q0.enqueue(f"j{i:02d}", "p", priority=i % 3)
        got, lock = [], threading.Lock()

        def run(name):
            q = self.q(lease=10_000)
            while True:
                j = q.claim(name)
                if j is None:
                    return
                with lock:
                    got.append(j["id"])
                self.assertTrue(q.complete(j["id"], name))

        ts = [threading.Thread(target=run, args=(f"w{k}",)) for k in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(got), [f"j{i:02d}" for i in range(n)])
        self.assertEqual(sorted(q0.effects()), sorted(got))
        self.assertEqual(len(q0.effects()), len(set(q0.effects())))

    def test_failing_first_attempts_under_contention_still_yield_exactly_one_effect_each(self):
        q0 = self.q(lease=10_000, max_attempts=3)
        n = 24
        for i in range(n):
            q0.enqueue(f"j{i:02d}", "p")
        attempts, lock = {}, threading.Lock()

        def run(name):
            q = self.q(lease=10_000, max_attempts=3)
            while True:
                j = q.claim(name)
                if j is None:
                    return
                with lock:
                    attempts[j["id"]] = max(attempts.get(j["id"], 0), j["attempt"])
                if j["attempt"] == 1:
                    self.assertTrue(q.fail(j["id"], name))
                else:
                    self.assertTrue(q.complete(j["id"], name))

        ts = [threading.Thread(target=run, args=(f"w{k}",)) for k in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(q0.effects()), [f"j{i:02d}" for i in range(n)])
        self.assertEqual(set(attempts.values()), {2})
        self.assertEqual(q0.dead_letters(), [])


if __name__ == "__main__":
    unittest.main()
