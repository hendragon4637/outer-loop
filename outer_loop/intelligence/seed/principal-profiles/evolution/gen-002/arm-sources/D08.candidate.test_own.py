"""Own acceptance tests for jobs.py. Run: python3 -m unittest test_own"""
import multiprocessing
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest

from jobs import JobQueue


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


class Base(unittest.TestCase):
    lease = 30
    max_attempts = 3

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "q.sqlite")
        self.clock = Clock()
        self.q = self.make()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, **kw):
        kw.setdefault("clock", self.clock)
        kw.setdefault("lease_seconds", self.lease)
        kw.setdefault("max_attempts", self.max_attempts)
        return JobQueue(self.path, **kw)

    def kill(self, job_id="j", worker="w"):
        """Claim then fail until the job is dead (max_attempts attempts)."""
        for _ in range(self.max_attempts):
            c = self.q.claim(worker)
            self.assertEqual(c["id"], job_id)
            self.q.fail(job_id, worker)
        self.assertEqual(self.q.status(job_id), "dead")


# ---------------------------------------------------------------- R1
class TestR1Enqueue(Base):
    def test_first_true_repeat_false(self):
        self.assertTrue(self.q.enqueue("a", "p"))
        self.assertFalse(self.q.enqueue("a", "other"))

    def test_repeat_changes_nothing(self):
        self.q.enqueue("a", "p")
        self.q.enqueue("a", "other")
        self.assertEqual(self.q.claim("w"), {"id": "a", "payload": "p", "attempt": 1})
        self.assertIsNone(self.q.claim("w"))

    def test_repeat_in_every_state(self):
        for i in "qrdx":
            self.q.enqueue(i, "p")
        self.q.claim("w")  # q running
        self.q.claim("w")  # r running
        self.assertTrue(self.q.complete("r", "w"))
        self.assertFalse(self.q.enqueue("q", "p"))  # running
        self.assertFalse(self.q.enqueue("r", "p"))  # done
        self.assertEqual(self.q.status("q"), "running")
        self.assertEqual(self.q.status("r"), "done")
        self.assertEqual(self.q.effects(), ["r"])

    def test_repeat_of_dead(self):
        self.q.enqueue("j", "p")
        self.kill()
        self.assertFalse(self.q.enqueue("j", "p"))
        self.assertEqual(self.q.status("j"), "dead")
        self.assertEqual(self.q.dead_letters(), ["j"])

    def test_unknown_status(self):
        self.assertEqual(self.q.status("nope"), "unknown")

    def test_bad_input(self):
        with self.assertRaises(TypeError):
            self.q.enqueue(1, "p")
        with self.assertRaises(TypeError):
            self.q.enqueue("a", 5)
        with self.assertRaises(ValueError):
            self.q.enqueue("", "p")


# ---------------------------------------------------------------- R2
class TestR2Claim(Base):
    def test_empty_returns_none(self):
        self.assertIsNone(self.q.claim("w"))

    def test_oldest_first_and_attempt_one(self):
        for i in "abc":
            self.q.enqueue(i, "p" + i)
        self.assertEqual(self.q.claim("w"), {"id": "a", "payload": "pa", "attempt": 1})
        self.assertEqual(self.q.claim("w")["id"], "b")
        self.assertEqual(self.q.claim("w")["id"], "c")
        self.assertIsNone(self.q.claim("w"))
        self.assertEqual(self.q.status("a"), "running")

    def test_leased_not_claimable_until_deadline(self):
        self.q.enqueue("j", "p")
        self.q.claim("w1")
        self.clock.advance(self.lease - 0.5)
        self.assertIsNone(self.q.claim("w2"))
        self.clock.advance(0.5)  # clock == deadline: expired
        c = self.q.claim("w2")
        self.assertEqual(c, {"id": "j", "payload": "p", "attempt": 2})

    def test_relase_by_same_worker_name(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(self.lease)
        self.assertEqual(self.q.claim("w")["attempt"], 2)

    def test_status_does_not_release(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(1000)
        self.assertEqual(self.q.status("j"), "running")
        self.assertEqual(self.q.status("j"), "running")
        self.assertEqual(self.q.claim("w2")["attempt"], 2)


# ---------------------------------------------------------------- R3
class TestR3Complete(Base):
    def test_complete_done_and_effects_order(self):
        for i in "abc":
            self.q.enqueue(i, "p")
        for i in "abc":
            self.q.claim("w")
        for i in "cab":
            self.assertTrue(self.q.complete(i, "w"))
        self.assertEqual(self.q.effects(), ["c", "a", "b"])
        self.assertEqual(self.q.status("a"), "done")

    def test_wrong_worker_false_no_change(self):
        self.q.enqueue("j", "p")
        self.q.claim("w1")
        self.assertFalse(self.q.complete("j", "w2"))
        self.assertEqual(self.q.status("j"), "running")
        self.assertEqual(self.q.effects(), [])
        self.assertTrue(self.q.complete("j", "w1"))

    def test_double_complete(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.assertTrue(self.q.complete("j", "w"))
        self.assertFalse(self.q.complete("j", "w"))
        self.assertEqual(self.q.effects(), ["j"])

    def test_not_claimed_and_unknown(self):
        self.q.enqueue("j", "p")
        self.assertFalse(self.q.complete("j", "w"))
        self.assertFalse(self.q.complete("zzz", "w"))
        self.assertEqual(self.q.status("j"), "queued")
        self.assertEqual(self.q.effects(), [])

    def test_expired_unreclaimed_may_complete(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(500)
        self.assertTrue(self.q.complete("j", "w"))
        self.assertEqual(self.q.effects(), ["j"])
        self.assertIsNone(self.q.claim("x"))

    def test_expired_and_reclaimed_cannot_complete(self):
        self.q.enqueue("j", "p")
        self.q.claim("w1")
        self.clock.advance(self.lease)
        self.q.claim("w2")
        self.assertFalse(self.q.complete("j", "w1"))
        self.assertEqual(self.q.effects(), [])
        self.assertTrue(self.q.complete("j", "w2"))
        self.assertEqual(self.q.effects(), ["j"])

    def test_same_name_relase_completes_once(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(self.lease)
        self.q.claim("w")
        self.assertTrue(self.q.complete("j", "w"))
        self.assertFalse(self.q.complete("j", "w"))
        self.assertEqual(self.q.effects(), ["j"])


# ---------------------------------------------------------------- R4
def _fixed_clock():
    return 1000.0  # same value as Clock() starts at


def _claim_then_die(path):
    q = JobQueue(path, clock=_fixed_clock)
    assert q.claim("doomed")["id"] == "j"
    os._exit(9)  # no cleanup, like a killed worker


class TestR4Restart(Base):
    def test_real_process_death_after_claim(self):
        self.q.enqueue("j", "p")
        p = multiprocessing.get_context("spawn").Process(target=_claim_then_die, args=(self.path,))
        p.start()
        p.join(60)
        self.assertEqual(p.exitcode, 9)
        q2 = self.make()
        self.assertEqual(q2.status("j"), "running")
        self.assertIsNone(q2.claim("w2"))
        self.clock.advance(self.lease)
        self.assertEqual(q2.claim("w2")["attempt"], 2)
        self.assertEqual(q2.effects(), [])

    def test_state_survives_reopen(self):
        self.q.enqueue("a", "pa")
        self.q.enqueue("b", "pb")
        self.q.claim("w")
        q2 = self.make()
        self.assertEqual(q2.status("a"), "running")
        self.assertEqual(q2.status("b"), "queued")
        self.assertFalse(q2.enqueue("a", "x"))
        self.assertEqual(q2.claim("w2"), {"id": "b", "payload": "pb", "attempt": 1})

    def test_leased_never_completed_claimable_after_expiry(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        del self.q
        q2 = self.make()
        self.assertIsNone(q2.claim("w2"))
        self.clock.advance(self.lease)
        self.assertEqual(q2.claim("w2")["attempt"], 2)

    def test_done_never_claimed_again(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.q.complete("j", "w")
        q2 = self.make()
        self.clock.advance(10**6)
        self.assertIsNone(q2.claim("w"))
        self.assertEqual(q2.effects(), ["j"])
        self.assertEqual(q2.status("j"), "done")

    def test_attempts_retry_time_and_dead_letters_survive(self):
        self.q.enqueue("r", "p")
        self.q.enqueue("d", "p")
        self.q.claim("w")                     # r attempt 1
        self.q.fail("r", "w", retry_after=100)
        q2 = self.make()
        self.assertEqual(q2.claim("w")["id"], "d")   # r not due yet
        for _ in range(self.max_attempts - 1):
            q2.fail("d", "w")
            q2.claim("w")
        q2.fail("d", "w")
        self.assertEqual(q2.dead_letters(), ["d"])
        q3 = self.make()
        self.assertEqual(q3.dead_letters(), ["d"])
        self.assertIsNone(q3.claim("w"))
        self.clock.advance(100)
        self.assertEqual(q3.claim("w"), {"id": "r", "payload": "p", "attempt": 2})

    def test_effects_never_duplicated_across_restart(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.q.complete("j", "w")
        for _ in range(3):
            q = self.make()
            q.claim("w")
            q.complete("j", "w")
        self.assertEqual(self.make().effects(), ["j"])

    def test_file_is_single_sqlite(self):
        self.q.enqueue("j", "p")
        con = sqlite3.connect(self.path)
        try:
            con.execute("select count(*) from jobs").fetchone()
        finally:
            con.close()


# ---------------------------------------------------------------- R5
def _proc_worker(path, name, out):
    q = JobQueue(path)
    got = []
    while True:
        c = q.claim(name)
        if c is None:
            break
        got.append(c["id"])
        assert q.complete(c["id"], name)
    with open(os.path.join(out, name), "w") as f:
        f.write("\n".join(got))


class TestR5Concurrency(Base):
    N = 60

    def test_threads_never_share_a_job(self):
        for i in range(self.N):
            self.q.enqueue("j%03d" % i, "p")
        claims, errors = [], []

        def run(name):
            try:
                q = self.make()
                while True:
                    c = q.claim(name)
                    if c is None:
                        return
                    claims.append(c["id"])
                    self.assertTrue(q.complete(c["id"], name))
            except Exception as e:  # pragma: no cover
                errors.append(e)

        ts = [threading.Thread(target=run, args=("t%d" % k,)) for k in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertEqual(len(claims), self.N)
        self.assertEqual(len(set(claims)), self.N)
        self.assertEqual(sorted(self.q.effects()), sorted(claims))
        self.assertEqual(len(self.q.effects()), self.N)

    def test_processes_never_share_a_job(self):
        for i in range(self.N):
            self.q.enqueue("j%03d" % i, "p")
        ctx = multiprocessing.get_context("spawn")
        ps = [ctx.Process(target=_proc_worker, args=(self.path, "p%d" % k, self.dir)) for k in range(4)]
        [p.start() for p in ps]
        [p.join(60) for p in ps]
        self.assertTrue(all(p.exitcode == 0 for p in ps))
        got = []
        for k in range(4):
            with open(os.path.join(self.dir, "p%d" % k)) as f:
                got += [x for x in f.read().split("\n") if x]
        self.assertEqual(len(got), self.N)
        self.assertEqual(len(set(got)), self.N)
        self.assertEqual(len(self.make().effects()), self.N)

    def test_threads_expired_lease_single_winner(self):
        self.q.enqueue("j", "p")
        self.q.claim("dead-worker")
        self.clock.advance(self.lease)
        wins = []

        def run(name):
            c = self.make().claim(name)
            if c:
                wins.append(name)

        ts = [threading.Thread(target=run, args=("t%d" % k,)) for k in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(wins), 1)


# ---------------------------------------------------------------- R6
class TestR6FailRetry(Base):
    def test_fail_requeues_attempt_continues(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.assertTrue(self.q.fail("j", "w"))
        self.assertEqual(self.q.status("j"), "queued")
        self.assertEqual(self.q.claim("w")["attempt"], 2)

    def test_retry_after_gate(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.q.fail("j", "w", retry_after=10)
        self.assertIsNone(self.q.claim("w"))
        self.clock.advance(9.99)
        self.assertIsNone(self.q.claim("w"))
        self.clock.advance(0.01)
        self.assertEqual(self.q.claim("w")["attempt"], 2)

    def test_dead_at_max_attempts(self):
        self.q.enqueue("j", "p")
        self.kill()
        self.assertIsNone(self.q.claim("w"))
        self.clock.advance(10**6)
        self.assertIsNone(self.q.claim("w"))
        self.assertEqual(self.q.effects(), [])
        self.assertEqual(self.q.dead_letters(), ["j"])

    def test_dead_letters_order(self):
        for i in "abc":
            self.q.enqueue(i, "p")
        # kill b, then c, then a
        order = ["b", "c", "a"]
        att = {i: 0 for i in "abc"}
        # claim all three once
        for _ in range(3):
            self.q.claim("w")
        for i in order:
            for _ in range(self.max_attempts - 1):
                self.assertTrue(self.q.fail(i, "w"))
                # reclaim until we get i back (others are leased, so only i is claimable)
                self.assertEqual(self.q.claim("w")["id"], i)
            self.assertTrue(self.q.fail(i, "w"))
            self.assertEqual(self.q.status(i), "dead")
        self.assertEqual(self.q.dead_letters(), order)

    def test_wrong_worker_false_no_change(self):
        self.q.enqueue("j", "p")
        self.q.claim("w1")
        self.assertFalse(self.q.fail("j", "w2"))
        self.assertEqual(self.q.status("j"), "running")
        self.assertIsNone(self.q.claim("w2"))

    def test_fail_expired_unreclaimed_counts(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(500)
        self.assertTrue(self.q.fail("j", "w", retry_after=5))
        self.assertEqual(self.q.status("j"), "queued")
        self.assertIsNone(self.q.claim("x"))
        self.clock.advance(5)
        self.assertEqual(self.q.claim("x")["attempt"], 2)

    def test_retry_time_counts_from_fail_time(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(20)
        self.q.fail("j", "w", retry_after=10)
        self.clock.advance(9)
        self.assertIsNone(self.q.claim("w"))
        self.clock.advance(1)
        self.assertIsNotNone(self.q.claim("w"))

    def test_fail_at_max_ignores_retry_after(self):
        self.q.enqueue("j", "p")
        for _ in range(self.max_attempts - 1):
            self.q.claim("w")
            self.q.fail("j", "w")
        self.q.claim("w")
        self.assertTrue(self.q.fail("j", "w", retry_after=5))
        self.assertEqual(self.q.status("j"), "dead")

    def test_max_attempts_one(self):
        self.max_attempts = 1
        q = self.make(max_attempts=1)
        q.enqueue("j", "p")
        q.claim("w")
        q.fail("j", "w")
        self.assertEqual(q.status("j"), "dead")


# ---------------------------------------------------------------- R7
class TestR7ExpiryExhaustion(Base):
    def test_exhausted_expired_goes_dead_and_claim_continues(self):
        self.q.enqueue("a", "pa")
        self.q.enqueue("b", "pb")
        for _ in range(self.max_attempts):
            self.assertEqual(self.q.claim("w")["id"], "a")
            self.clock.advance(self.lease)
        # a is at attempt 3, expired. claim must kill it and hand out b
        c = self.q.claim("w2")
        self.assertEqual(c, {"id": "b", "payload": "pb", "attempt": 1})
        self.assertEqual(self.q.status("a"), "dead")
        self.assertEqual(self.q.dead_letters(), ["a"])
        self.assertEqual(self.q.effects(), [])

    def test_exhausted_expired_alone_returns_none(self):
        self.q.enqueue("a", "p")
        for _ in range(self.max_attempts):
            self.q.claim("w")
            self.clock.advance(self.lease)
        self.assertEqual(self.q.status("a"), "running")  # status alone never changes state
        self.assertEqual(self.q.status("a"), "running")
        self.assertIsNone(self.q.claim("w"))
        self.assertEqual(self.q.status("a"), "dead")
        self.assertEqual(self.q.dead_letters(), ["a"])

    def test_not_dead_before_expiry(self):
        self.q.enqueue("a", "p")
        for _ in range(self.max_attempts - 1):
            self.q.claim("w")
            self.clock.advance(self.lease)
        self.q.claim("w")  # attempt 3 live
        self.assertIsNone(self.q.claim("x"))
        self.assertEqual(self.q.status("a"), "running")

    def test_dead_by_expiry_cannot_complete(self):
        self.q.enqueue("a", "p")
        for _ in range(self.max_attempts):
            self.q.claim("w")
            self.clock.advance(self.lease)
        self.q.claim("x")
        self.assertFalse(self.q.complete("a", "w"))
        self.assertEqual(self.q.effects(), [])

    def test_two_exhausted_die_in_scan_order(self):
        self.q.enqueue("a", "p")
        self.q.enqueue("b", "p")
        for _ in range(self.max_attempts):
            self.q.claim("w")
            self.q.claim("w")
            self.clock.advance(self.lease)
        self.q.enqueue("c", "p")
        self.assertEqual(self.q.claim("w")["id"], "c")
        self.assertEqual(self.q.dead_letters(), ["a", "b"])


# ---------------------------------------------------------------- R8
class TestR8Heartbeat(Base):
    def test_extends_deadline(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(20)
        self.assertTrue(self.q.heartbeat("j", "w"))
        self.clock.advance(29)  # 49 since claim, 29 since heartbeat
        self.assertIsNone(self.q.claim("x"))
        self.clock.advance(1)
        self.assertEqual(self.q.claim("x")["attempt"], 2)

    def test_expired_cannot_be_revived_even_unreclaimed(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(self.lease)  # exactly at deadline: expired
        self.assertFalse(self.q.heartbeat("j", "w"))
        self.assertEqual(self.q.claim("x")["attempt"], 2)  # deadline was not moved

    def test_wrong_worker_false_no_change(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(10)
        self.assertFalse(self.q.heartbeat("j", "other"))
        self.clock.advance(20)
        self.assertEqual(self.q.claim("x")["attempt"], 2)

    def test_not_leased_or_unknown(self):
        self.q.enqueue("j", "p")
        self.assertFalse(self.q.heartbeat("j", "w"))
        self.assertFalse(self.q.heartbeat("zzz", "w"))

    def test_done_and_dead_false(self):
        self.q.enqueue("a", "p")
        self.q.enqueue("b", "p")
        self.q.claim("w")
        self.q.complete("a", "w")
        self.assertFalse(self.q.heartbeat("a", "w"))
        self.q.claim("w")
        for _ in range(self.max_attempts - 1):
            self.q.fail("b", "w")
            self.q.claim("w")
        self.q.fail("b", "w")
        self.assertFalse(self.q.heartbeat("b", "w"))

    def test_heartbeat_persists_across_restart(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.clock.advance(25)
        self.q.heartbeat("j", "w")
        q2 = self.make()
        self.clock.advance(29)
        self.assertIsNone(q2.claim("x"))
        self.clock.advance(1)
        self.assertIsNotNone(q2.claim("x"))



# ---------------------------------------------------------------- E1 evidence_gap
class TestE1EvidenceGap(Base):
    """Unsupported claim: restart + re-run is safe, leases unnecessary. Tested, not trusted."""

    def test_live_lease_blocks_restarted_worker(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        restarted = self.make()           # worker restarts, wants to "re-run what it was doing"
        self.assertIsNone(restarted.claim("w"))
        self.assertIsNone(restarted.claim("w-new-name"))

    def test_crash_after_effect_before_complete_leaves_no_effect(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")                 # worker does the external effect, then dies
        self.assertEqual(self.make().effects(), [])
        self.assertEqual(self.make().status("j"), "running")

    def test_late_rerun_commits_once(self):
        # Limit A6: the external effect may run twice (at-least-once); the commit record is once.
        self.q.enqueue("j", "p")
        self.q.claim("w1")
        self.clock.advance(self.lease)
        self.assertEqual(self.q.claim("w2")["attempt"], 2)
        self.assertTrue(self.q.complete("j", "w2"))
        self.assertFalse(self.q.complete("j", "w1"))
        self.assertEqual(self.q.effects(), ["j"])


# ---------------------------------------------------------------- E2 state_transition_gap
class TestE2StateTransitions(Base):
    CALLS = ("complete", "fail", "heartbeat")

    def call(self, q, name, job, worker):
        return getattr(q, name)(job, worker)

    def snapshot(self):
        con = sqlite3.connect(self.path)
        try:
            rows = con.execute("select * from jobs order by 1").fetchall()
        finally:
            con.close()
        return rows, self.q.effects(), self.q.dead_letters()

    def test_stale_after_relase_refused_for_all_calls(self):
        for name in self.CALLS:
            with self.subTest(call=name):
                jid = "j-" + name
                self.q.enqueue(jid, "p")
                self.q.claim("A")
                self.clock.advance(self.lease)
                self.q.claim("B")
                before = self.snapshot()
                self.assertFalse(self.call(self.q, name, jid, "A"))
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.q.status(jid), "running")
                # B is unharmed
                self.assertTrue(self.q.heartbeat(jid, "B"))
                self.assertTrue(self.q.complete(jid, "B"))
                self.clock.advance(1000)

    def test_stale_fail_does_not_requeue_bs_job(self):
        self.q.enqueue("j", "p")
        self.q.claim("A")
        self.clock.advance(self.lease)
        self.q.claim("B")
        self.assertFalse(self.q.fail("j", "A"))
        self.assertIsNone(self.q.claim("C"))

    def test_stale_after_restart_of_queue_object(self):
        self.q.enqueue("j", "p")
        self.q.claim("A")
        self.clock.advance(self.lease)
        q2 = self.make()
        q2.claim("B")
        for name in self.CALLS:
            self.assertFalse(self.call(self.make(), name, "j", "A"))
        self.assertEqual(self.q.effects(), [])

    def test_done_refuses_everyone(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.q.complete("j", "w")
        before = self.snapshot()
        for worker in ("w", "other"):
            for name in self.CALLS:
                self.assertFalse(self.call(self.q, name, "j", worker), (name, worker))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.q.status("j"), "done")

    def test_dead_refuses_everyone(self):
        self.q.enqueue("j", "p")
        self.kill()
        before = self.snapshot()
        for worker in ("w", "other"):
            for name in self.CALLS:
                self.assertFalse(self.call(self.q, name, "j", worker), (name, worker))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.q.status("j"), "dead")
        self.assertEqual(self.q.effects(), [])

    def test_dead_by_expiry_refuses_former_holder(self):
        self.q.enqueue("a", "p")
        for _ in range(self.max_attempts):
            self.q.claim("w")
            self.clock.advance(self.lease)
        self.assertIsNone(self.q.claim("x"))   # a goes dead
        before = self.snapshot()
        for name in self.CALLS:
            self.assertFalse(self.call(self.q, name, "a", "w"))
        self.assertEqual(self.snapshot(), before)

    def test_queued_and_unknown_refuse(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.q.fail("j", "w")             # back to queued; w is stale now
        before = self.snapshot()
        for name in self.CALLS:
            self.assertFalse(self.call(self.q, name, "j", "w"))
            self.assertFalse(self.call(self.q, name, "ghost", "w"))
        self.assertEqual(self.snapshot(), before)

    def test_fail_then_complete_by_same_worker_refused(self):
        self.q.enqueue("j", "p")
        self.q.claim("w")
        self.assertTrue(self.q.fail("j", "w"))
        self.assertFalse(self.q.complete("j", "w"))
        self.assertFalse(self.q.fail("j", "w"))
        self.assertEqual(self.q.effects(), [])


# ---------------------------------------------------------------- E3 late_change_interacts
class TestE3Priority(Base):
    def test_higher_number_first_then_oldest(self):
        self.q.enqueue("a", "p", priority=0)
        self.q.enqueue("b", "p", priority=5)
        self.q.enqueue("c", "p", priority=5)
        self.q.enqueue("d", "p", priority=1)
        order = [self.q.claim("w")["id"] for _ in range(4)]
        self.assertEqual(order, ["b", "c", "d", "a"])

    def test_default_priority_is_zero_and_negative_sorts_last(self):
        self.q.enqueue("n", "p", priority=-1)
        self.q.enqueue("z", "p")
        self.assertEqual([self.q.claim("w")["id"] for _ in range(2)], ["z", "n"])

    def test_reenqueue_keeps_priority(self):  # R1
        self.q.enqueue("a", "p", priority=1)
        self.q.enqueue("b", "p", priority=2)
        self.assertFalse(self.q.enqueue("a", "p", priority=9))
        self.assertEqual(self.q.claim("w")["id"], "b")

    def test_leased_high_priority_not_claimable_next_is_returned(self):  # R2
        self.q.enqueue("hi", "p", priority=9)
        self.q.enqueue("lo", "p", priority=0)
        self.assertEqual(self.q.claim("w1")["id"], "hi")
        self.assertEqual(self.q.claim("w2")["id"], "lo")
        self.assertIsNone(self.q.claim("w3"))

    def test_fail_keeps_original_position(self):  # R6
        for i in "abc":
            self.q.enqueue(i, "p")
        self.assertEqual(self.q.claim("w")["id"], "a")
        self.q.fail("a", "w")
        c = self.q.claim("w")
        self.assertEqual((c["id"], c["attempt"]), ("a", 2))   # not behind b, c

    def test_fail_keeps_priority(self):
        self.q.enqueue("lo", "p", priority=0)
        self.q.enqueue("hi", "p", priority=5)
        self.assertEqual(self.q.claim("w")["id"], "hi")
        self.q.fail("hi", "w")
        self.assertEqual(self.q.claim("w")["id"], "hi")

    def test_expiry_relase_keeps_position_and_priority(self):  # R2/R7
        self.q.enqueue("a", "p", priority=1)
        self.q.enqueue("b", "p", priority=1)
        self.q.enqueue("c", "p", priority=0)
        self.q.claim("w")                  # a leased
        self.q.claim("w")                  # b leased
        self.clock.advance(self.lease)
        self.assertEqual(self.q.claim("x")["id"], "a")   # expired a before expired b before c
        self.assertEqual(self.q.claim("x")["id"], "b")
        self.assertEqual(self.q.claim("x")["id"], "c")

    def test_retry_time_not_arrived_is_skipped_not_waited(self):  # R6
        self.q.enqueue("a", "p", priority=5)
        self.q.enqueue("b", "p", priority=0)
        self.q.claim("w")
        self.q.fail("a", "w", retry_after=100)
        self.assertEqual(self.q.claim("w")["id"], "b")
        self.q.fail("b", "w")
        self.assertEqual(self.q.claim("w")["id"], "b")     # a still not due
        self.clock.advance(100)
        self.q.fail("b", "w")
        self.assertEqual(self.q.claim("w")["id"], "a")     # due, higher priority wins

    def test_due_retry_goes_before_later_enqueued_equal_priority(self):
        self.q.enqueue("a", "p")
        self.q.enqueue("b", "p")
        self.q.claim("w")
        self.q.fail("a", "w", retry_after=5)
        self.clock.advance(5)
        self.assertEqual(self.q.claim("w")["id"], "a")

    def test_priority_survives_restart(self):  # R4
        self.q.enqueue("lo", "p", priority=0)
        self.q.enqueue("hi", "p", priority=7)
        q2 = self.make()
        self.assertEqual(q2.claim("w")["id"], "hi")

    def test_exhausted_high_priority_dies_and_next_by_priority_returned(self):  # R7
        self.q.enqueue("hi", "p", priority=9)
        self.q.enqueue("mid", "p", priority=5)
        self.q.enqueue("lo", "p", priority=1)
        for _ in range(self.max_attempts):
            self.assertEqual(self.q.claim("w")["id"], "hi")
            self.clock.advance(self.lease)
        self.assertEqual(self.q.claim("w2")["id"], "mid")
        self.assertEqual(self.q.status("hi"), "dead")
        self.assertEqual(self.q.dead_letters(), ["hi"])

    def test_priority_bad_type(self):
        with self.assertRaises(TypeError):
            self.q.enqueue("a", "p", priority="high")


if __name__ == "__main__":
    unittest.main()
