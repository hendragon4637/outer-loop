import threading
import unittest

from jobs import JobRunner


class Flaky:
    """Raises RuntimeError for the first `fails` calls, then returns 'ok'."""

    def __init__(self, fails):
        self.fails, self.calls = fails, 0

    def __call__(self):
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError("boom%d" % self.calls)
        return "ok"


class Stop(BaseException):
    pass


class SubmitTests(unittest.TestCase):
    def test_invalid_args_change_nothing(self):
        r = JobRunner()
        for args in [("", len), (None, len), (1, len), ("a", None), ("a", len, 0), ("a", len, -1),
                     ("a", len, True), ("a", len, 1.0), ("a", len, "2")]:
            with self.assertRaises(ValueError):
                r.submit(*args)
        self.assertIsNone(r.status("a"))
        self.assertEqual(r.status(""), None)

    def test_new_and_idempotent_resubmit(self):
        r, f = JobRunner(), Flaky(0)
        self.assertTrue(r.submit("a", f))
        self.assertEqual(r.status("a"), "pending")
        self.assertTrue(r.submit("a", f, 3))
        self.assertEqual(r.attempts("a"), 0)

    def test_conflicting_resubmit(self):
        r, f = JobRunner(), Flaky(0)
        r.submit("a", f, 2)
        with self.assertRaises(ValueError):
            r.submit("a", f, 3)
        with self.assertRaises(ValueError):
            r.submit("a", Flaky(0), 2)
        self.assertEqual(r.run("a"), "done")  # still the original job

    def test_resubmit_finished_job_does_not_rerun_or_reset(self):
        r, f = JobRunner(), Flaky(0)
        r.submit("a", f)
        r.run("a")
        self.assertTrue(r.submit("a", f))
        self.assertEqual((r.status("a"), r.attempts("a"), r.result("a")), ("done", 1, "ok"))
        self.assertEqual(r.run("a"), "done")
        self.assertEqual(f.calls, 1)


class RunTests(unittest.TestCase):
    def test_success_first_call(self):
        r, f = JobRunner(), Flaky(0)
        r.submit("a", f)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual((r.attempts("a"), r.result("a"), r.error("a")), (1, "ok", None))

    def test_retries_then_success(self):
        r, f = JobRunner(), Flaky(2)
        r.submit("a", f, 3)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual((f.calls, r.attempts("a"), r.error("a")), (3, 3, None))

    def test_all_fail_keeps_last_exception(self):
        r, f = JobRunner(), Flaky(99)
        r.submit("a", f, 3)
        self.assertEqual(r.run("a"), "failed")
        self.assertEqual((f.calls, r.attempts("a")), (3, 3))
        self.assertEqual(str(r.error("a")), "boom3")
        self.assertIsNone(r.result("a"))

    def test_max_attempts_one_never_retries(self):
        r, f = JobRunner(), Flaky(99)
        r.submit("a", f, 1)
        self.assertEqual(r.run("a"), "failed")
        self.assertEqual(f.calls, 1)

    def test_max_attempts_one_success(self):
        r, f = JobRunner(), Flaky(0)
        r.submit("a", f, 1)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual(f.calls, 1)

    def test_max_attempts_three_is_two_retries(self):
        r, f = JobRunner(), Flaky(2)
        r.submit("a", f, 3)
        self.assertEqual(r.run("a"), "done")
        r2, g = JobRunner(), Flaky(3)
        r2.submit("a", g, 3)
        self.assertEqual(r2.run("a"), "failed")
        self.assertEqual(g.calls, 3)

    def test_finished_jobs_call_fn_zero_times(self):
        r, ok, bad = JobRunner(), Flaky(0), Flaky(99)
        r.submit("ok", ok)
        r.submit("bad", bad, 2)
        r.run("ok"), r.run("bad")
        for _ in range(3):
            self.assertEqual(r.run("ok"), "done")
            self.assertEqual(r.run("bad"), "failed")
        self.assertEqual((ok.calls, bad.calls), (1, 2))
        self.assertEqual(r.attempts("bad"), 2)

    def test_unknown_and_non_str(self):
        r = JobRunner()
        for x in ("nope", None, 1, b"a", ["a"], {}):
            self.assertIsNone(r.run(x))
            self.assertIsNone(r.status(x))
            self.assertEqual(r.attempts(x), 0)
            self.assertIsNone(r.result(x))
            self.assertIsNone(r.error(x))

    def test_falsy_result_stored(self):
        r = JobRunner()
        r.submit("a", lambda: 0)
        r.run("a")
        self.assertEqual(r.result("a"), 0)
        r.submit("n", lambda: None)
        r.run("n")
        self.assertIsNone(r.result("n"))
        self.assertEqual(r.status("n"), "done")


class BaseExceptionTests(unittest.TestCase):
    def test_propagates_job_not_lost_attempt_kept(self):
        calls = []

        def fn():
            calls.append(1)
            if len(calls) == 1:
                raise Stop()
            return "ok"

        ev = []
        r = JobRunner(ev.append)
        r.submit("a", fn, 3)
        with self.assertRaises(Stop):
            r.run("a")
        self.assertEqual((r.status("a"), r.attempts("a"), r.error("a")), ("pending", 1, None))
        self.assertEqual(ev, [])
        self.assertEqual(r.run("a"), "done")
        self.assertEqual(len(calls), 2)  # total calls stay within max_attempts

    def test_total_calls_never_exceed_max_attempts(self):
        calls = []

        def fn():
            calls.append(1)
            raise Stop()

        ev = []
        r = JobRunner(ev.append)
        r.submit("a", fn, 2)
        for _ in range(2):
            with self.assertRaises(Stop):
                r.run("a")
        self.assertEqual(r.run("a"), "failed")  # budget spent: finalise, do not call again
        self.assertEqual(len(calls), 2)
        self.assertIsInstance(r.error("a"), Stop)
        self.assertEqual([e["event"] for e in ev], ["failed"])

    def test_waiter_not_stuck_after_base_exception(self):
        gate, n = threading.Event(), []

        def fn():
            n.append(1)
            if len(n) == 1:
                gate.wait(2)
                raise Stop()
            return "ok"

        r = JobRunner()
        r.submit("a", fn, 3)
        out = {}

        def first():
            try:
                r.run("a")
            except Stop:
                out["first"] = "stop"

        t1 = threading.Thread(target=first)
        t1.start()
        while not n:
            pass
        t2 = threading.Thread(target=lambda: out.setdefault("second", r.run("a")))
        t2.start()
        gate.set()
        t1.join(5), t2.join(5)
        self.assertEqual(out, {"first": "stop", "second": "done"})


class EventTests(unittest.TestCase):
    def test_event_after_status_change_once(self):
        seen = []
        r = JobRunner(lambda e: seen.append((e, r.status(e["job_id"]), r.attempts(e["job_id"]))))
        r.submit("a", Flaky(0))
        r.submit("b", Flaky(99), 2)
        r.run("a"), r.run("b")
        self.assertEqual(seen, [({"job_id": "a", "event": "done"}, "done", 1),
                                ({"job_id": "b", "event": "failed"}, "failed", 2)])

    def test_no_event_for_retry_noop_unknown_or_valueerror(self):
        ev = []
        r = JobRunner(ev.append)
        f = Flaky(0)
        r.submit("a", f)
        r.run("a")
        self.assertEqual(len(ev), 1)
        # silent in contract: repeated run, resubmit, unknown id, rejected submit -> no side effect
        r.run("a")
        r.run("a")
        r.submit("a", f)
        r.run("zzz")
        r.run(None)
        with self.assertRaises(ValueError):
            r.submit("a", f, 9)
        with self.assertRaises(ValueError):
            r.submit("", f)
        self.assertEqual(len(ev), 1)
        r.submit("bad", Flaky(99), 1)
        r.run("bad")
        r.run("bad")
        self.assertEqual([e["event"] for e in ev], ["done", "failed"])

    def test_raising_on_event_leaves_no_trace(self):
        def boom(e):
            raise KeyError("cb")

        for fails, maxa in [(0, 3), (1, 3), (99, 2)]:
            r = JobRunner(boom)
            f = Flaky(fails)
            r.submit("a", f, maxa)
            with self.assertRaises(KeyError):
                r.run("a")
            self.assertEqual((r.status("a"), r.attempts("a"), r.result("a"), r.error("a")),
                             ("pending", 0, None, None))

    def test_raising_on_event_after_base_exception_restores_to_before_run(self):
        state = {"n": 0}

        def fn():
            state["n"] += 1
            if state["n"] == 1:
                raise Stop()
            return "ok"

        def cb(e):
            raise KeyError

        r = JobRunner(cb)
        r.submit("a", fn, 3)
        with self.assertRaises(Stop):
            r.run("a")
        with self.assertRaises(KeyError):
            r.run("a")
        self.assertEqual((r.status("a"), r.attempts("a")), ("pending", 1))

    def test_later_run_after_rollback_starts_again(self):
        fail_once = [True]

        def cb(e):
            if fail_once[0]:
                fail_once[0] = False
                raise KeyError("cb")

        ev = []
        r = JobRunner(lambda e: (cb(e), ev.append(e)))
        f = Flaky(0)
        r.submit("a", f)
        with self.assertRaises(KeyError):
            r.run("a")
        self.assertEqual(r.run("a"), "done")
        self.assertEqual((f.calls, r.attempts("a")), (2, 1))
        self.assertEqual(len(ev), 1)

    def test_exception_propagates_unchanged(self):
        err = KeyError("same")

        def cb(e):
            raise err

        r = JobRunner(cb)
        r.submit("a", Flaky(0))
        try:
            r.run("a")
        except KeyError as got:
            self.assertIs(got, err)

    def test_reentrant_run_from_fn_and_event(self):
        r = JobRunner(lambda e: seen.append(r.run(e["job_id"])))
        seen = []

        def fn():
            seen.append(r.run("a"))
            return 1

        r.submit("a", fn)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual(seen, ["pending", "done"])
        self.assertEqual(r.attempts("a"), 1)


class ConcurrencyTests(unittest.TestCase):
    def test_many_threads_one_runner_one_outcome(self):
        n, lock, events = 32, threading.Lock(), []
        f = Flaky(2)
        r = JobRunner(lambda e: events.append(e))
        r.submit("a", f, 3)
        barrier, out = threading.Barrier(n), []

        def work():
            barrier.wait()
            s = r.run("a")
            with lock:
                out.append(s)

        ts = [threading.Thread(target=work) for _ in range(n)]
        [t.start() for t in ts]
        [t.join(10) for t in ts]
        self.assertEqual(out, ["done"] * n)
        self.assertEqual(f.calls, 3)
        self.assertEqual(r.attempts("a"), 3)
        self.assertEqual(len(events), 1)

    def test_waiters_get_final_status_not_pending(self):
        gate, started = threading.Event(), threading.Event()

        def fn():
            started.set()
            gate.wait(5)
            return "v"

        r = JobRunner()
        r.submit("a", fn)
        out = []
        ts = [threading.Thread(target=lambda: out.append(r.run("a"))) for _ in range(8)]
        ts[0].start()
        started.wait(5)
        [t.start() for t in ts[1:]]
        self.assertEqual(r.status("a"), "pending")  # not yet committed to other threads
        gate.set()
        [t.join(10) for t in ts]
        self.assertEqual(out, ["done"] * 8)

    def test_rollback_under_concurrency(self):
        n, calls = 8, []

        def cb(e):
            calls.append(1)
            if len(calls) == 1:
                raise KeyError

        f = Flaky(0)
        r = JobRunner(cb)
        r.submit("a", f)
        out, errs, lock = [], [], threading.Lock()
        barrier = threading.Barrier(n)

        def work():
            barrier.wait()
            try:
                s = r.run("a")
            except KeyError:
                s = "err"
            with lock:
                out.append(s)

        ts = [threading.Thread(target=work) for _ in range(n)]
        [t.start() for t in ts]
        [t.join(10) for t in ts]
        self.assertEqual(sorted(out), ["done"] * (n - 1) + ["err"])
        self.assertEqual(r.status("a"), "done")
        self.assertEqual(len(calls), 2)

    def test_concurrent_submit_run_distinct_jobs(self):
        r = JobRunner()
        fs = {str(i): Flaky(i % 3) for i in range(40)}
        ts = [threading.Thread(target=lambda k=k, f=f: (r.submit(k, f), r.run(k))) for k, f in fs.items()]
        [t.start() for t in ts]
        [t.join(10) for t in ts]
        for k, f in fs.items():
            self.assertEqual(r.status(k), "done")
            self.assertEqual(f.calls, int(k) % 3 + 1)

    def test_concurrent_same_submit(self):
        r, f = JobRunner(), Flaky(0)
        res = []
        ts = [threading.Thread(target=lambda: res.append(r.submit("a", f))) for _ in range(16)]
        [t.start() for t in ts]
        [t.join(5) for t in ts]
        self.assertEqual(res, [True] * 16)


if __name__ == "__main__":
    unittest.main()
