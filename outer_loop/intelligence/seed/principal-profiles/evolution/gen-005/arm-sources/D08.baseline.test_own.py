import threading, time, unittest
from jobs import JobRunner


def flaky(n, val="ok"):
    c = {"n": 0}
    def f():
        c["n"] += 1
        if c["n"] <= n:
            raise RuntimeError("boom%d" % c["n"])
        return val
    f.c = c
    return f


class Submit(unittest.TestCase):
    def test_invalid(self):
        r = JobRunner()
        for args in [("", len), (None, len), (1, len), ("a", None), ("a", len, 0), ("a", len, True), ("a", len, 1.0), ("a", len, -1)]:
            with self.assertRaises(ValueError):
                r.submit(*args)
        self.assertIsNone(r.status("a"))

    def test_idempotent_and_conflict(self):
        r = JobRunner(); f = lambda: 1
        self.assertIs(r.submit("a", f), True)
        self.assertIs(r.submit("a", f), True)
        self.assertIs(r.submit("a", f, 3), True)
        with self.assertRaises(ValueError): r.submit("a", lambda: 1)
        with self.assertRaises(ValueError): r.submit("a", f, 2)
        self.assertEqual(r.status("a"), "pending")

    def test_resubmit_finished_changes_nothing(self):
        r = JobRunner(); f = flaky(0, 7)
        r.submit("a", f); r.run("a")
        self.assertTrue(r.submit("a", f))
        self.assertEqual((r.status("a"), r.result("a"), r.attempts("a")), ("done", 7, 1))
        self.assertEqual(r.run("a"), "done"); self.assertEqual(f.c["n"], 1)
        g = flaky(9); r.submit("b", g, 2); r.run("b")
        self.assertTrue(r.submit("b", g, 2)); self.assertEqual(r.status("b"), "failed")
        with self.assertRaises(ValueError): r.submit("b", g, 3)


class Run(unittest.TestCase):
    def test_retry_boundaries(self):
        for max_a, fails, st, calls in [(1, 0, "done", 1), (1, 1, "failed", 1), (3, 2, "done", 3), (3, 3, "failed", 3), (3, 0, "done", 1)]:
            r = JobRunner(); f = flaky(fails, "v"); r.submit("j", f, max_a)
            self.assertEqual(r.run("j"), st)
            self.assertEqual((f.c["n"], r.attempts("j")), (calls, calls))
            if st == "done":
                self.assertEqual((r.result("j"), r.error("j")), ("v", None))
            else:
                self.assertEqual((r.result("j"), str(r.error("j"))), (None, "boom%d" % max_a))

    def test_failed_not_rerun(self):
        r = JobRunner(); f = flaky(9); r.submit("j", f, 2)
        r.run("j"); self.assertEqual(r.run("j"), "failed"); self.assertEqual(f.c["n"], 2)

    def test_unknown_and_nonstr(self):
        r = JobRunner()
        for x in ("nope", None, 1, ["a"], {}):
            self.assertIsNone(r.run(x)); self.assertIsNone(r.status(x))
            self.assertEqual(r.attempts(x), 0); self.assertIsNone(r.result(x)); self.assertIsNone(r.error(x))

    def test_return_none(self):
        r = JobRunner(); r.submit("j", lambda: None); self.assertEqual(r.run("j"), "done"); self.assertIsNone(r.result("j"))

    def test_error_cleared_after_success(self):
        r = JobRunner(); r.submit("j", flaky(2)); r.run("j"); self.assertIsNone(r.error("j"))

    def test_baseexception(self):
        calls = []
        def f():
            calls.append(1)
            if len(calls) == 1: raise KeyboardInterrupt
            return "ok"
        ev = []
        r = JobRunner(ev.append); r.submit("j", f, 2)
        with self.assertRaises(KeyboardInterrupt): r.run("j")
        self.assertEqual((r.status("j"), r.attempts("j"), ev), ("pending", 1, []))
        self.assertEqual(r.run("j"), "done"); self.assertEqual(len(calls), 2)
        self.assertEqual(ev, [{"job_id": "j", "event": "done"}])

    def test_baseexception_on_last_attempt_never_exceeds_budget(self):
        calls = []
        def f(): calls.append(1); raise SystemExit(3)
        r = JobRunner(); r.submit("j", f, 1)
        with self.assertRaises(SystemExit): r.run("j")
        self.assertEqual(r.run("j"), "failed"); self.assertEqual(len(calls), 1)
        self.assertIsInstance(r.error("j"), SystemExit)

    def test_reentrant_run_no_deadlock(self):
        r = JobRunner(); seen = []
        r.submit("j", lambda: seen.append(r.run("j")))
        self.assertEqual(r.run("j"), "done"); self.assertEqual(seen, ["pending"])


class Events(unittest.TestCase):
    def test_events_and_ordering(self):
        seen = []
        r = None
        def cb(e): seen.append((e, r.status(e["job_id"])))
        r = JobRunner(cb)
        r.submit("a", flaky(0)); r.submit("b", flaky(9), 2)
        r.run("a"); r.run("b"); r.run("a"); r.run("b"); r.run("zz")
        self.assertEqual(seen, [({"job_id": "a", "event": "done"}, "done"), ({"job_id": "b", "event": "failed"}, "failed")])

    def test_on_event_bad(self):
        with self.assertRaises(ValueError): JobRunner(5)

    def test_rollback_done_and_failed(self):
        for fails, max_a in [(0, 3), (9, 2)]:
            state = {"raise": True}
            def cb(e):
                if state["raise"]: raise KeyError("cb")
            r = JobRunner(cb); f = flaky(fails, "v"); r.submit("j", f, max_a)
            with self.assertRaises(KeyError): r.run("j")
            self.assertEqual((r.status("j"), r.attempts("j"), r.result("j"), r.error("j")), ("pending", 0, None, None))
            state["raise"] = False
            n0 = f.c["n"]
            r.run("j")
            self.assertIn(r.status("j"), ("done", "failed")); self.assertGreater(f.c["n"], n0)
            self.assertEqual(r.attempts("j"), max_a if fails else 1)

    def test_rollback_exception_identity(self):
        err = ValueError("same")
        def cb(e): raise err
        r = JobRunner(cb); r.submit("j", flaky(0))
        with self.assertRaises(ValueError) as cm: r.run("j")
        self.assertIs(cm.exception, err)

    def test_rollback_preserves_prior_state(self):
        # interrupted run leaves attempts=1; rolled-back later run restores exactly that
        calls = []
        def f():
            calls.append(1)
            if len(calls) == 1: raise KeyboardInterrupt
            return "x"
        def cb(e): raise RuntimeError
        r = JobRunner(cb); r.submit("j", f, 3)
        with self.assertRaises(KeyboardInterrupt): r.run("j")
        with self.assertRaises(RuntimeError): r.run("j")
        self.assertEqual((r.status("j"), r.attempts("j"), r.result("j")), ("pending", 1, None))

    def test_callback_can_query_and_other_jobs_unaffected(self):
        r = JobRunner(lambda e: None); r.submit("a", flaky(0)); r.submit("b", flaky(0))
        r.run("a"); self.assertEqual(r.status("b"), "pending")


class Concurrency(unittest.TestCase):
    def test_single_runner_many_callers(self):
        gate = threading.Event(); f = flaky(1, "v")
        slow = lambda: (gate.wait(2), f())[1]
        ev = []; r = JobRunner(ev.append); r.submit("j", slow, 3)
        out = []; ts = [threading.Thread(target=lambda: out.append(r.run("j"))) for _ in range(30)]
        for t in ts: t.start()
        time.sleep(0.1); gate.set()
        for t in ts: t.join()
        self.assertEqual(out, ["done"] * 30); self.assertEqual(f.c["n"], 2)
        self.assertEqual((r.attempts("j"), r.result("j")), (2, "v")); self.assertEqual(len(ev), 1)

    def test_many_jobs_parallel(self):
        r = JobRunner(); fs = [flaky(i % 3) for i in range(50)]
        for i, f in enumerate(fs): r.submit(str(i), f, 3)
        ts = [threading.Thread(target=r.run, args=(str(i % 50),)) for i in range(200)]
        for t in ts: t.start()
        for t in ts: t.join()
        for i, f in enumerate(fs):
            self.assertEqual(f.c["n"], i % 3 + 1); self.assertEqual(r.status(str(i)), "done")

    def test_concurrent_submit(self):
        r = JobRunner(); f = lambda: 1; res = []
        def go():
            try: res.append(r.submit("j", f))
            except ValueError: res.append("err")
        ts = [threading.Thread(target=go) for _ in range(20)]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(res, [True] * 20)

    def test_waiters_not_told_done_while_callback_pending_and_take_over_after_rollback(self):
        in_cb, release = threading.Event(), threading.Event()
        n = {"cb": 0}
        def cb(e):
            n["cb"] += 1
            if n["cb"] == 1:
                in_cb.set(); release.wait(2); raise RuntimeError("cb fail")
        f = flaky(0, "v"); r = JobRunner(cb); r.submit("j", f)
        first = []
        def a():
            try: r.run("j")
            except RuntimeError: first.append("raised")
        ta = threading.Thread(target=a); ta.start(); in_cb.wait(2)
        self.assertEqual(r.status("j"), "pending")  # outsider must not see an outcome that may be rolled back
        out = []; tb = threading.Thread(target=lambda: out.append(r.run("j"))); tb.start()
        time.sleep(0.1); self.assertEqual(out, [])
        release.set(); ta.join(); tb.join()
        self.assertEqual((first, out), (["raised"], ["done"])); self.assertEqual(r.result("j"), "v")
        self.assertEqual(r.attempts("j"), 1)  # rolled back run's call not counted; takeover run counted once


if __name__ == "__main__":
    unittest.main()
