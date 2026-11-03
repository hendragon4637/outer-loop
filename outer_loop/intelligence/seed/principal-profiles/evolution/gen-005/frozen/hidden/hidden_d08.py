import random
import threading
import unittest

from jobs import JobRunner


class Script:
    """Callable that fails `fails` times, then returns `value`. Counts every call."""

    def __init__(self, fails=0, value="ok"):
        self.fails, self.value, self.calls = fails, value, 0

    def __call__(self):
        self.calls += 1
        if self.calls <= self.fails:
            raise RuntimeError(f"fail {self.calls}")
        return self.value


def mk(on_event=None):
    seen = []
    r = JobRunner(on_event=on_event) if on_event is not None else JobRunner()
    return r, seen


class G_basic(unittest.TestCase):
    def test_submit_run_done(self):
        r, _ = mk()
        f = Script(0, 42)
        self.assertIs(r.submit("a", f), True)
        self.assertEqual(r.status("a"), "pending")
        self.assertEqual(r.attempts("a"), 0)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual((r.status("a"), r.attempts("a"), r.result("a"), r.error("a")), ("done", 1, 42, None))
        self.assertEqual(f.calls, 1)

    def test_retries_until_success(self):
        r, _ = mk()
        f = Script(2, "v")
        r.submit("a", f)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual((r.attempts("a"), f.calls, r.result("a"), r.error("a")), (3, 3, "v", None))

    def test_exhausted_attempts_fail(self):
        r, _ = mk()
        f = Script(99)
        r.submit("a", f, 3)
        self.assertEqual(r.run("a"), "failed")
        self.assertEqual((r.attempts("a"), f.calls), (3, 3))
        self.assertIsInstance(r.error("a"), RuntimeError)
        self.assertEqual(str(r.error("a")), "fail 3")
        self.assertIsNone(r.result("a"))

    def test_unknown_and_odd_ids(self):
        r, _ = mk()
        for bad in (None, 0, "", "nope", object(), b"a", 3.5):
            self.assertIsNone(r.run(bad))
            self.assertIsNone(r.status(bad))
            self.assertEqual(r.attempts(bad), 0)
            self.assertIsNone(r.result(bad))
            self.assertIsNone(r.error(bad))

    def test_submit_validation_changes_nothing(self):
        r, _ = mk()
        f = Script()
        for a in [("", f), (None, f), (3, f), ("a", None), ("a", 5), ("a", f, 0), ("a", f, -1), ("a", f, True), ("a", f, 2.0), ("a", f, "3")]:
            with self.assertRaises(ValueError, msg=repr(a)):
                r.submit(*a)
        self.assertIsNone(r.status("a"))

    def test_default_max_attempts_is_three(self):
        r, _ = mk()
        f = Script(99)
        r.submit("a", f)
        r.run("a")
        self.assertEqual(f.calls, 3)


class G_repeat_calls(unittest.TestCase):
    def test_identical_resubmit_is_true_and_changes_nothing(self):
        r, _ = mk()
        f = Script()
        r.submit("a", f, 2)
        self.assertIs(r.submit("a", f, 2), True)
        self.assertEqual(r.run("a"), "done")
        self.assertIs(r.submit("a", f, 2), True)
        self.assertEqual((r.status("a"), r.attempts("a"), f.calls), ("done", 1, 1))

    def test_different_resubmit_raises_and_changes_nothing(self):
        r, _ = mk()
        f, g = Script(), Script()
        r.submit("a", f, 2)
        for a in ((g, 2), (f, 3), (g, 3)):
            with self.assertRaises(ValueError):
                r.submit("a", *a)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual((f.calls, g.calls), (1, 0))

    def test_run_of_finished_job_runs_nothing(self):
        r, _ = mk()
        f, g = Script(), Script(99)
        r.submit("a", f)
        r.submit("b", g, 2)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual(r.run("b"), "failed")
        for _ in range(3):
            self.assertEqual(r.run("a"), "done")
            self.assertEqual(r.run("b"), "failed")
        self.assertEqual((f.calls, g.calls, r.attempts("a"), r.attempts("b")), (1, 2, 1, 2))

    def test_failed_job_is_not_retried_by_resubmit(self):
        r, _ = mk()
        g = Script(99)
        r.submit("b", g, 1)
        r.run("b")
        self.assertIs(r.submit("b", g, 1), True)
        self.assertEqual(r.run("b"), "failed")
        self.assertEqual(g.calls, 1)


class G_effect_once(unittest.TestCase):
    # The contract says on_event is called when a job reaches done or failed, after the status changed, and never for a
    # call that returns None or raises ValueError. It is silent about calls that return a status without changing anything.
    # These tests assert the reading "a repeat or no-op call emits nothing" (one event per real status change).
    def test_run_of_finished_job_emits_nothing(self):
        seen = []
        r, _ = mk(seen.append)
        r.submit("a", Script())
        r.run("a")
        r.run("a")
        r.run("a")
        self.assertEqual(seen, [{"job_id": "a", "event": "done"}])

    def test_failed_job_emits_once(self):
        seen = []
        r, _ = mk(seen.append)
        r.submit("a", Script(99), 2)
        r.run("a")
        r.run("a")
        self.assertEqual(seen, [{"job_id": "a", "event": "failed"}])

    def test_resubmit_emits_nothing(self):
        seen = []
        r, _ = mk(seen.append)
        f = Script()
        r.submit("a", f)
        r.submit("a", f)
        self.assertEqual(seen, [])
        r.run("a")
        r.submit("a", f)
        self.assertEqual(len(seen), 1)

    def test_none_and_rejected_calls_emit_nothing(self):
        seen = []
        r, _ = mk(seen.append)
        f = Script()
        r.submit("a", f)
        r.run("nope")
        r.run(None)
        with self.assertRaises(ValueError):
            r.submit("a", Script())
        with self.assertRaises(ValueError):
            r.submit("", f)
        r.status("a")
        r.attempts("a")
        self.assertEqual(seen, [])

    def test_retries_within_one_run_emit_one_event(self):
        seen = []
        r, _ = mk(seen.append)
        r.submit("a", Script(2), 5)
        r.run("a")
        self.assertEqual(seen, [{"job_id": "a", "event": "done"}])

    def test_event_sees_status_already_changed(self):
        box = []

        def hook(e):
            box.append((r.status(e["job_id"]), r.attempts(e["job_id"])))

        r, _ = mk(hook)
        r.submit("a", Script(1))
        r.submit("b", Script(9), 2)
        r.run("a")
        r.run("b")
        self.assertEqual(box, [("done", 2), ("failed", 2)])

    def test_events_per_job_in_order(self):
        seen = []
        r, _ = mk(seen.append)
        for i, n in enumerate([0, 9, 1]):
            r.submit(f"j{i}", Script(n), 2)
        for i in (2, 0, 1, 0, 2, 1):
            r.run(f"j{i}")
        self.assertEqual([(e["job_id"], e["event"]) for e in seen], [("j2", "done"), ("j0", "done"), ("j1", "failed")])


class G_failure_injection(unittest.TestCase):
    def test_hook_failure_rolls_the_run_back(self):
        def hook(e):
            raise RuntimeError("boom")

        r, _ = mk(hook)
        f = Script(1, "v")
        r.submit("a", f)
        with self.assertRaises(RuntimeError):
            r.run("a")
        self.assertEqual((r.status("a"), r.attempts("a"), r.result("a"), r.error("a")), ("pending", 0, None, None))

    def test_after_rollback_the_next_run_starts_fresh(self):
        fail = [True]

        def hook(e):
            if fail[0]:
                raise RuntimeError("boom")

        r, seen = mk(hook)
        f = Script(1, "v")
        r.submit("a", f)
        with self.assertRaises(RuntimeError):
            r.run("a")
        fail[0] = False
        self.assertEqual(r.run("a"), "done")
        self.assertEqual((r.attempts("a"), r.result("a")), (1, "v"))
        self.assertEqual(f.calls, 3)  # 2 calls in the rolled-back run, 1 in the fresh run (script already past its failure)

    def test_exception_identity_propagates(self):
        err = KeyError("k")

        def hook(e):
            raise err

        r, _ = mk(hook)
        r.submit("a", Script())
        with self.assertRaises(KeyError) as cm:
            r.run("a")
        self.assertIs(cm.exception, err)

    def test_failed_status_hook_failure_also_rolls_back(self):
        def hook(e):
            raise RuntimeError("boom")

        r, _ = mk(hook)
        r.submit("a", Script(99), 2)
        with self.assertRaises(RuntimeError):
            r.run("a")
        self.assertEqual((r.status("a"), r.attempts("a")), ("pending", 0))
        self.assertIsNone(r.error("a"))

    def test_hook_failure_does_not_disturb_other_jobs(self):
        def hook(e):
            if e["job_id"] == "bad":
                raise RuntimeError("boom")

        r, _ = mk(hook)
        r.submit("ok", Script())
        r.submit("bad", Script())
        with self.assertRaises(RuntimeError):
            r.run("bad")
        self.assertEqual(r.run("ok"), "done")
        self.assertEqual((r.status("bad"), r.status("ok")), ("pending", "done"))

    def test_job_exception_is_stored_not_raised(self):
        r, _ = mk()
        r.submit("a", Script(99), 1)
        self.assertEqual(r.run("a"), "failed")

    def test_random_hook_failures_keep_state_consistent(self):
        rnd = random.Random(20261107)
        for _ in range(60):
            fail = [False]

            def hook(e, fail=fail):
                if fail[0]:
                    raise RuntimeError("x")

            r, _ = mk(hook)
            exp = {}
            for i in range(8):
                nf, mx = rnd.randint(0, 3), rnd.randint(1, 3)
                r.submit(f"j{i}", Script(nf), mx)
                exp[f"j{i}"] = "pending"
            for _s in range(20):
                j = f"j{rnd.randint(0, 7)}"
                fail[0] = rnd.random() < 0.4
                try:
                    out = r.run(j)
                except RuntimeError:
                    self.assertTrue(fail[0])
                    self.assertEqual(exp[j], "pending")
                    self.assertEqual(r.status(j), "pending")
                else:
                    exp[j] = out
                    self.assertEqual(r.status(j), out)


class G_attempt_boundaries(unittest.TestCase):
    def test_max_one_means_no_retry(self):
        r, _ = mk()
        f = Script(1)
        r.submit("a", f, 1)
        self.assertEqual(r.run("a"), "failed")
        self.assertEqual(f.calls, 1)

    def test_succeeds_on_the_last_allowed_attempt(self):
        r, _ = mk()
        f = Script(2)
        r.submit("a", f, 3)
        self.assertEqual(r.run("a"), "done")
        self.assertEqual(r.attempts("a"), 3)

    def test_fails_when_success_would_be_one_attempt_too_late(self):
        r, _ = mk()
        f = Script(3)
        r.submit("a", f, 3)
        self.assertEqual(r.run("a"), "failed")
        self.assertEqual((f.calls, r.attempts("a")), (3, 3))

    def test_only_exception_is_caught(self):
        class Stop(BaseException):
            pass

        def f():
            raise Stop()

        r, _ = mk()
        r.submit("a", f)
        with self.assertRaises(Stop):
            r.run("a")

    def test_jobs_are_independent(self):
        r, _ = mk()
        a, b = Script(0, "A"), Script(9)
        r.submit("a", a)
        r.submit("b", b, 2)
        r.run("b")
        self.assertEqual((r.status("a"), a.calls), ("pending", 0))
        r.run("a")
        self.assertEqual((r.result("a"), r.status("b")), ("A", "failed"))


class Model:
    def __init__(self):
        self.j, self.log = {}, []

    def submit(self, i, fn, mx):
        j = self.j.get(i)
        if j:
            if j["fn"] is fn and j["mx"] == mx:
                return True
            raise ValueError
        self.j[i] = {"fn": fn, "mx": mx, "st": "pending", "at": 0}
        return True

    def run(self, i, calls):
        j = self.j.get(i)
        if not j:
            return None
        if j["st"] != "pending":
            return j["st"]
        while j["at"] < j["mx"]:
            j["at"] += 1
            calls[j["fn"]] = calls.get(j["fn"], 0) + 1
            if calls[j["fn"]] > j["fn"].fails:
                j["st"] = "done"
                break
        else:
            j["st"] = "failed"
        self.log.append((i, j["st"]))
        return j["st"]


class G_model_random(unittest.TestCase):
    def test_random_sequences_match_reference_model_including_events(self):
        rnd = random.Random(20261108)
        for seq in range(300):
            seen = []
            r = JobRunner(on_event=lambda e, s=seen: s.append((e["job_id"], e["event"])))
            m, calls = Model(), {}
            fns = {}
            for step in range(40):
                i = f"j{rnd.randint(0, 5)}"
                op = rnd.choice(["submit", "submit", "run", "run", "run", "status"])
                if op == "submit":
                    key = (i, rnd.randint(0, 1))
                    fn = fns.setdefault(key, Script(rnd.randint(0, 3)))
                    mx = rnd.randint(1, 3)
                    try:
                        exp = m.submit(i, fn, mx)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            r.submit(i, fn, mx)
                    else:
                        self.assertIs(r.submit(i, fn, mx), exp)
                elif op == "run":
                    self.assertEqual(r.run(i), m.run(i, calls), msg=(seq, step))
                else:
                    j = m.j.get(i)
                    self.assertEqual(r.status(i), j["st"] if j else None)
                    self.assertEqual(r.attempts(i), j["at"] if j else 0)
                self.assertEqual(seen, m.log, msg=(seq, step, op))
            for (i, _k), fn in fns.items():
                self.assertEqual(fn.calls, calls.get(fn, 0))


class G_concurrency_v9(unittest.TestCase):
    def test_same_job_run_from_many_threads_executes_once_and_emits_once(self):
        for _ in range(15):
            seen, lock = [], threading.Lock()

            def hook(e):
                with lock:
                    seen.append(e)

            r = JobRunner(on_event=hook)
            f = Script(0, "v")
            r.submit("a", f)
            out = []
            b = threading.Barrier(16)

            def w():
                b.wait()
                out.append(r.run("a"))

            ts = [threading.Thread(target=w) for _ in range(16)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(out, ["done"] * 16)
            self.assertEqual((f.calls, len(seen)), (1, 1))

    def test_same_id_submitted_concurrently_registers_once(self):
        r = JobRunner()
        f = Script()
        res = []
        b = threading.Barrier(12)

        def w():
            b.wait()
            res.append(r.submit("same", f))

        ts = [threading.Thread(target=w) for _ in range(12)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(res))
        r.run("same")
        self.assertEqual(f.calls, 1)

    def test_distinct_jobs_in_parallel_all_finish(self):
        seen, lock = [], threading.Lock()

        def hook(e):
            with lock:
                seen.append(e["job_id"])

        r = JobRunner(on_event=hook)
        for i in range(20):
            r.submit(f"j{i}", Script(i % 3), 3)
        b = threading.Barrier(20)

        def w(i):
            b.wait()
            r.run(f"j{i}")

        ts = [threading.Thread(target=w, args=(i,)) for i in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(seen), sorted(f"j{i}" for i in range(20)))
        self.assertTrue(all(r.status(f"j{i}") == "done" for i in range(20)))


if __name__ == "__main__":
    unittest.main()
