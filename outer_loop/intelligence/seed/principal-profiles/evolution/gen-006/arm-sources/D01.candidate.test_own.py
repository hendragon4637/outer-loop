import threading
import unittest

from tickets import TicketDesk


class Clk:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


class Rec:
    def __init__(self, desk_ref=None):
        self.calls = []
        self.free_seen = []
        self.desk = desk_ref

    def __call__(self, d):
        self.calls.append(d)
        if self.desk:
            self.free_seen.append(self.desk[0].free(d["event"]))


def mk(seats=10, notify=None):
    c = Clk()
    d = TicketDesk(clock=c, notify=notify)
    d.add_seats("e", seats)
    return d, c


class Basics(unittest.TestCase):
    def test_add_seats_validation(self):
        d = TicketDesk()
        for ev, q in [("", 1), (None, 1), (1, 1), ("e", 0), ("e", -1), ("e", True), ("e", 1.0), ("e", "1")]:
            with self.assertRaises(ValueError):
                d.add_seats(ev, q)
        self.assertEqual(d.free("e"), 0)
        d.add_seats("e", 3)
        d.add_seats("e", 2)
        self.assertEqual(d.free("e"), 5)

    def test_free_unknown_and_odd_never_raises(self):
        d = TicketDesk()
        self.assertEqual(d.free("nope"), 0)
        self.assertEqual(d.free(["x"]), 0)
        self.assertEqual(d.free(None), 0)

    def test_hold_validation_changes_nothing(self):
        d, _ = mk()
        bad = [("", "e", 1, 5), (1, "e", 1, 5), ("h", "", 1, 5), ("h", 1, 1, 5), ("h", "e", 0, 5),
               ("h", "e", True, 5), ("h", "e", 1.0, 5), ("h", "e", 1, 0), ("h", "e", 1, -1),
               ("h", "e", 1, True), ("h", "e", 1, float("nan")), ("h", "e", 1, "5"), ("h", "e", 1, None)]
        for a in bad:
            with self.assertRaises(ValueError, msg=a):
                d.hold(*a)
        self.assertEqual(d.free("e"), 10)
        self.assertFalse(d.confirm("h"))

    def test_hold_boundaries(self):
        d, _ = mk(5)
        self.assertFalse(d.hold("a", "e", 6, 10))       # free+1
        self.assertEqual(d.free("e"), 5)
        self.assertTrue(d.hold("a", "e", 5, 10))        # qty == free
        self.assertEqual(d.free("e"), 0)
        self.assertFalse(d.hold("b", "e", 1, 10))
        self.assertFalse(d.hold("c", "unknown", 1, 10))  # unknown event: False, not an error
        self.assertEqual(d.free("unknown"), 0)

    def test_int_ttl_and_float_ttl(self):
        d, c = mk()
        self.assertTrue(d.hold("a", "e", 1, 3))
        self.assertTrue(d.hold("b", "e", 1, 0.5))
        c.t += 1
        self.assertEqual(d.free("e"), 9)


class Expiry(unittest.TestCase):  # E1
    def test_end_exclusive(self):
        d, c = mk(3)
        t = c.t
        d.hold("h", "e", 2, 10)
        c.t = t + 9.999
        self.assertEqual(d.free("e"), 1)
        c.t = t + 10
        self.assertEqual(d.free("e"), 3)
        self.assertFalse(d.confirm("h"))
        self.assertFalse(d.cancel("h"))
        self.assertEqual(d.free("e"), 3)

    def test_active_at_start(self):
        d, c = mk(3)
        d.hold("h", "e", 2, 10)
        self.assertEqual(d.free("e"), 1)
        self.assertTrue(d.confirm("h"))

    def test_cancel_just_before_end_ok(self):
        d, c = mk(3)
        d.hold("h", "e", 2, 10)
        c.t += 9.5
        self.assertTrue(d.cancel("h"))

    def test_expired_seats_reusable_at_boundary(self):
        d, c = mk(2)
        d.hold("a", "e", 2, 10)
        c.t += 10
        self.assertTrue(d.hold("b", "e", 2, 10))
        self.assertFalse(d.confirm("a"))

    def test_confirmed_never_expires(self):
        d, c = mk(2)
        d.hold("a", "e", 2, 10)
        d.confirm("a")
        c.t += 1e9
        self.assertEqual(d.free("e"), 0)
        self.assertTrue(d.confirm("a"))
        self.assertFalse(d.cancel("a"))

    def test_rehold_after_expiry_and_cancel_as_new(self):
        d, c = mk(5)
        d.hold("a", "e", 2, 10)
        c.t += 10
        self.assertTrue(d.hold("a", "e", 4, 10))  # different qty ok after expiry
        self.assertEqual(d.free("e"), 1)
        d.cancel("a")
        self.assertTrue(d.hold("a", "e", 1, 10))
        self.assertEqual(d.free("e"), 4)

    def test_repeat_hold_does_not_extend_ttl(self):
        d, c = mk(5)
        d.hold("a", "e", 2, 10)
        c.t += 6
        self.assertTrue(d.hold("a", "e", 2, 10))
        c.t += 4  # original end reached
        self.assertEqual(d.free("e"), 5)
        self.assertFalse(d.confirm("a"))

    def test_expired_hold_not_revived_by_clock_going_back(self):
        d, c = mk(5)
        d.hold("a", "e", 2, 10)
        c.t += 10
        self.assertFalse(d.confirm("a"))  # purge
        c.t -= 5
        self.assertFalse(d.confirm("a"))  # fail closed


class Semantics(unittest.TestCase):  # R4, R5, R6, E3
    def test_repeat_hold(self):
        d, _ = mk(5)
        self.assertTrue(d.hold("a", "e", 2, 10))
        self.assertTrue(d.hold("a", "e", 2, 99))
        self.assertEqual(d.free("e"), 3)
        for args in [("a", "e", 3, 10), ("a", "f", 2, 10)]:
            with self.assertRaises(ValueError):
                d.hold(*args)
        self.assertEqual(d.free("e"), 3)

    def test_repeat_hold_when_no_free_seats_still_true(self):
        d, _ = mk(2)
        d.hold("a", "e", 2, 10)
        self.assertTrue(d.hold("a", "e", 2, 10))  # existing hold, not a new demand

    def test_confirmed_hold_again(self):
        d, _ = mk(5)
        d.hold("a", "e", 2, 10)
        d.confirm("a")
        self.assertTrue(d.hold("a", "e", 2, 10))
        self.assertEqual(d.free("e"), 3)
        with self.assertRaises(ValueError):
            d.hold("a", "e", 1, 10)
        with self.assertRaises(ValueError):
            d.hold("a", "other", 2, 10)
        self.assertEqual(d.free("e"), 3)

    def test_confirm_twice_consumes_once(self):
        d, _ = mk(5)
        d.hold("a", "e", 2, 10)
        self.assertTrue(d.confirm("a"))
        self.assertTrue(d.confirm("a"))
        self.assertEqual(d.free("e"), 3)

    def test_confirm_cancel_unknown_and_nonstr(self):
        d, _ = mk()
        for bad in [None, 1, ["a"], {"a": 1}, b"a", ("a",)]:
            self.assertFalse(d.confirm(bad))
            self.assertFalse(d.cancel(bad))
        self.assertFalse(d.confirm("zz"))
        self.assertFalse(d.cancel("zz"))
        self.assertFalse(d.confirm(""))

    def test_cancel_frees_and_second_cancel_false(self):
        d, _ = mk(5)
        d.hold("a", "e", 2, 10)
        self.assertTrue(d.cancel("a"))
        self.assertEqual(d.free("e"), 5)
        self.assertFalse(d.cancel("a"))
        self.assertFalse(d.confirm("a"))

    def test_cancel_confirmed_false_seats_kept(self):
        d, _ = mk(5)
        d.hold("a", "e", 2, 10)
        d.confirm("a")
        self.assertFalse(d.cancel("a"))
        self.assertEqual(d.free("e"), 3)

    def test_events_independent(self):
        d, _ = mk(2)
        d.add_seats("f", 1)
        d.hold("a", "e", 2, 10)
        self.assertEqual(d.free("f"), 1)
        self.assertTrue(d.hold("b", "f", 1, 10))

    def test_hold_id_shared_across_events_rejected(self):
        d, _ = mk(2)
        d.add_seats("f", 2)
        d.hold("a", "e", 1, 10)
        with self.assertRaises(ValueError):
            d.hold("a", "f", 1, 10)


class Notify(unittest.TestCase):  # E2 + playbook rule: side effect once per real state change
    def test_payloads_and_state_visible(self):
        ref = []
        r = Rec(ref)
        d, _ = mk(5, notify=r)
        ref.append(d)
        d.hold("a", "e", 2, 10)
        d.confirm("a")
        d.hold("b", "e", 1, 10)
        d.cancel("b")
        self.assertEqual(r.calls, [
            {"kind": "held", "hold_id": "a", "event": "e", "qty": 2},
            {"kind": "confirmed", "hold_id": "a", "event": "e", "qty": 2},
            {"kind": "held", "hold_id": "b", "event": "e", "qty": 1},
            {"kind": "cancelled", "hold_id": "b", "event": "e", "qty": 1}])
        self.assertEqual(r.free_seen, [3, 3, 2, 3])

    def test_retries_noops_failures_do_not_notify(self):
        r = Rec()
        d, c = mk(2, notify=r)
        d.hold("a", "e", 2, 10)             # 1 held
        d.hold("a", "e", 2, 10)             # retry
        d.hold("a", "e", 2, 10)             # retry
        d.hold("b", "e", 1, 10)             # False
        with self.assertRaises(ValueError):
            d.hold("a", "e", 1, 10)
        with self.assertRaises(ValueError):
            d.hold("", "e", 1, 10)
        d.confirm("a")                      # 1 confirmed
        d.confirm("a")                      # retry
        d.cancel("a")                       # False: confirmed
        d.cancel("zz")
        d.confirm("zz")
        d.confirm(None)
        d.hold("a", "e", 2, 10)             # confirmed repeat
        self.assertEqual([x["kind"] for x in r.calls], ["held", "confirmed"])

    def test_cancel_retry_once_and_expired_no_notify(self):
        r = Rec()
        d, c = mk(2, notify=r)
        d.hold("a", "e", 1, 10)
        d.cancel("a")
        d.cancel("a")
        d.hold("b", "e", 1, 10)
        c.t += 10
        d.confirm("b")
        d.cancel("b")
        self.assertEqual([x["kind"] for x in r.calls], ["held", "cancelled", "held"])

    def test_rehold_after_expiry_notifies_as_new(self):
        r = Rec()
        d, c = mk(2, notify=r)
        d.hold("a", "e", 1, 10)
        c.t += 10
        d.hold("a", "e", 1, 10)
        self.assertEqual([x["kind"] for x in r.calls], ["held", "held"])

    def _boom(self, kinds):
        err = RuntimeError("boom")

        def n(d):
            if d["kind"] in kinds:
                raise err
        return n, err

    def test_notify_raises_on_held_no_trace(self):
        n, err = self._boom({"held"})
        d, _ = mk(3, notify=n)
        with self.assertRaises(RuntimeError) as cm:
            d.hold("a", "e", 2, 10)
        self.assertIs(cm.exception, err)
        self.assertEqual(d.free("e"), 3)
        self.assertFalse(d.confirm("a"))
        self.assertFalse(d.cancel("a"))
        d._notify = None
        self.assertTrue(d.hold("a", "e", 3, 10))  # id and seats fully reusable, even other args

    def test_notify_raises_on_confirmed_no_trace(self):
        n, err = self._boom({"confirmed"})
        d, c = mk(3, notify=n)
        d.hold("a", "e", 2, 10)
        with self.assertRaises(RuntimeError) as cm:
            d.confirm("a")
        self.assertIs(cm.exception, err)
        self.assertEqual(d.free("e"), 1)
        c.t += 10                      # still an ordinary expiring hold
        self.assertEqual(d.free("e"), 3)
        self.assertFalse(d.confirm("a"))

    def test_notify_raises_on_confirmed_then_retry_works(self):
        n, _ = self._boom({"confirmed"})
        d, _ = mk(3, notify=n)
        d.hold("a", "e", 2, 10)
        with self.assertRaises(RuntimeError):
            d.confirm("a")
        d._notify = None
        self.assertTrue(d.confirm("a"))
        self.assertEqual(d.free("e"), 1)

    def test_notify_raises_on_cancelled_no_trace(self):
        n, err = self._boom({"cancelled"})
        d, c = mk(3, notify=n)
        d.hold("a", "e", 2, 10)
        with self.assertRaises(RuntimeError) as cm:
            d.cancel("a")
        self.assertIs(cm.exception, err)
        self.assertEqual(d.free("e"), 1)
        self.assertTrue(d.confirm("a"))  # hold intact with original expiry
        self.assertEqual(d.free("e"), 1)

    def test_notify_raises_cancel_keeps_original_expiry(self):
        n, _ = self._boom({"cancelled"})
        d, c = mk(3, notify=n)
        d.hold("a", "e", 2, 10)
        c.t += 5
        with self.assertRaises(RuntimeError):
            d.cancel("a")
        c.t += 5
        self.assertEqual(d.free("e"), 3)

    def test_notify_baseexception_rolls_back(self):
        def n(d):
            raise KeyboardInterrupt
        d, _ = mk(3, notify=n)
        with self.assertRaises(KeyboardInterrupt):
            d.hold("a", "e", 2, 10)
        self.assertEqual(d.free("e"), 3)

    def test_notify_can_call_free_and_other_methods_reentrantly(self):
        seen = []
        d, _ = mk(3)
        d._notify = lambda p: seen.append((d.free("e"), d.confirm("zz")))
        d.hold("a", "e", 1, 10)
        self.assertEqual(seen, [(2, False)])

    def test_clock_error_leaves_no_trace(self):
        broken = [False]

        def clk():
            if broken[0]:
                raise OSError("clock")
            return 1.0
        d = TicketDesk(clock=clk)
        d.add_seats("e", 2)
        broken[0] = True
        with self.assertRaises(OSError):
            d.hold("a", "e", 1, 5)
        broken[0] = False
        self.assertEqual(d.free("e"), 2)


class Concurrency(unittest.TestCase):  # R7
    def run_threads(self, fns):
        errs = []
        start = threading.Barrier(len(fns))

        def wrap(f):
            def w():
                start.wait()
                try:
                    f()
                except BaseException as e:  # noqa
                    errs.append(e)
            return w
        ts = [threading.Thread(target=wrap(f)) for f in fns]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
            self.assertFalse(t.is_alive(), "deadlock")
        self.assertEqual(errs, [])

    def test_no_oversell_distinct_ids(self):
        for _ in range(10):
            d, _c = mk(37)
            res = []
            lock = threading.Lock()

            def f(i):
                def g():
                    r = d.hold("h%d" % i, "e", 1, 100)
                    with lock:
                        res.append(r)
                return g
            self.run_threads([f(i) for i in range(200)])
            self.assertEqual(sum(res), 37)
            self.assertEqual(d.free("e"), 0)

    def test_no_oversell_mixed_sizes(self):
        d, _c = mk(50)
        res = {}
        lock = threading.Lock()

        def f(i):
            def g():
                q = 1 + i % 4
                r = d.hold("h%d" % i, "e", q, 100)
                with lock:
                    res[i] = (r, q)
            return g
        self.run_threads([f(i) for i in range(120)])
        got = sum(q for r, q in res.values() if r)
        self.assertLessEqual(got, 50)
        self.assertEqual(d.free("e"), 50 - got)
        self.assertGreaterEqual(d.free("e"), 0)

    def test_same_id_race_single_hold_single_notify(self):
        r = Rec()
        d, _c = mk(5, notify=r)
        out = []
        self.run_threads([lambda: out.append(d.hold("same", "e", 3, 100)) for _ in range(60)])
        self.assertEqual(out, [True] * 60)
        self.assertEqual(d.free("e"), 2)
        self.assertEqual(len(r.calls), 1)

    def test_confirm_race_single_notify_and_seats(self):
        r = Rec()
        d, _c = mk(5, notify=r)
        d.hold("a", "e", 3, 100)
        out = []
        self.run_threads([lambda: out.append(d.confirm("a")) for _ in range(60)])
        self.assertEqual(out, [True] * 60)
        self.assertEqual(sum(1 for x in r.calls if x["kind"] == "confirmed"), 1)
        self.assertEqual(d.free("e"), 2)

    def test_confirm_vs_cancel_exactly_one_wins(self):
        for _ in range(30):
            r = Rec()
            d, _c = mk(5, notify=r)
            d.hold("a", "e", 3, 100)
            out = {}
            self.run_threads([lambda: out.__setitem__("c", d.confirm("a")),
                              lambda: out.__setitem__("x", d.cancel("a"))])
            self.assertNotEqual(out["c"] and out["x"], True)
            kinds = [x["kind"] for x in r.calls]
            if out["c"]:
                self.assertEqual(d.free("e"), 2)
                self.assertNotIn("cancelled", kinds)
            else:
                self.assertEqual(d.free("e"), 5)
                self.assertTrue(out["x"])
                self.assertNotIn("confirmed", kinds)

    def test_cancel_race_one_winner(self):
        r = Rec()
        d, _c = mk(5, notify=r)
        d.hold("a", "e", 3, 100)
        out = []
        self.run_threads([lambda: out.append(d.cancel("a")) for _ in range(40)])
        self.assertEqual(sum(out), 1)
        self.assertEqual(d.free("e"), 5)
        self.assertEqual(len(r.calls), 2)

    def test_stress_invariant_via_notify(self):
        # notify runs under the desk lock, so free() seen there is a consistent snapshot.
        bad = []
        ref = []

        def n(p):
            f = ref[0].free("e")
            if f < 0 or f > 20:
                bad.append(f)
        d, _c = mk(20, notify=n)
        ref.append(d)
        confirmed = []
        lock = threading.Lock()

        def worker(w):
            def g():
                for i in range(100):
                    h = "w%d-%d" % (w, i % 7)
                    d.hold(h, "e", 1 + (i % 7) % 3, 1000)
                    if i % 3 == 0 and d.confirm(h):
                        with lock:
                            confirmed.append(h)
                    elif i % 3 == 1:
                        d.cancel(h)
            return g
        self.run_threads([worker(w) for w in range(16)])
        self.assertEqual(bad, [])
        self.assertTrue(0 <= d.free("e") <= 20)

    def test_failing_notify_under_contention_leaves_exact_state(self):
        n_ok = [0]
        lock = threading.Lock()

        def n(p):
            with lock:
                n_ok[0] += 1
                if n_ok[0] % 2 == 0:
                    raise RuntimeError("x")
        d, _c = mk(30, notify=n)
        res = []

        def f(i):
            def g():
                try:
                    res.append(d.hold("h%d" % i, "e", 1, 100))
                except RuntimeError:
                    res.append("err")
            return g
        self.run_threads([f(i) for i in range(100)])
        self.assertEqual(d.free("e"), 30 - res.count(True))
        self.assertGreaterEqual(d.free("e"), 0)
        self.assertTrue(res.count("err") > 0)


if __name__ == "__main__":
    unittest.main()
