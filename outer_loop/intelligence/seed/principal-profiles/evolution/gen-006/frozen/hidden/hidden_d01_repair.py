import random
import threading
import unittest

from tickets import TicketDesk


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def mk(seats=None, notify=None):
    c = Clock()
    d = TicketDesk(c, notify=notify) if notify is not None else TicketDesk(c)
    for k, v in (seats or {}).items():
        d.add_seats(k, v)
    return d, c


class G_basic(unittest.TestCase):
    def test_add_and_free(self):
        d, c = mk({"x": 5})
        self.assertEqual(d.free("x"), 5)
        self.assertEqual(d.free("nope"), 0)
        d.add_seats("x", 2)
        self.assertEqual(d.free("x"), 7)

    def test_add_validation_changes_nothing(self):
        d, c = mk({"x": 5})
        for ev, q in [("", 1), (None, 1), ("x", 0), ("x", -1), ("x", True), ("x", 1.0), (3, 1)]:
            with self.assertRaises(ValueError):
                d.add_seats(ev, q)
        self.assertEqual(d.free("x"), 5)

    def test_hold_confirm_cancel(self):
        d, c = mk({"x": 5})
        self.assertIs(d.hold("h1", "x", 3, 10), True)
        self.assertEqual(d.free("x"), 2)
        self.assertIs(d.hold("h2", "x", 3, 10), False)
        self.assertEqual(d.free("x"), 2)
        self.assertIs(d.confirm("h1"), True)
        self.assertEqual(d.free("x"), 2)
        self.assertIs(d.cancel("h1"), False)
        self.assertIs(d.hold("h3", "x", 2, 10), True)
        self.assertIs(d.cancel("h3"), True)
        self.assertEqual(d.free("x"), 2)

    def test_unknown_and_odd_ids(self):
        d, c = mk({"x": 1})
        for bad in (None, 0, "", "zz", object(), 3.5, [], {}, b"h"):
            self.assertIs(d.confirm(bad), False)
            self.assertIs(d.cancel(bad), False)
        self.assertIs(d.hold("h", "never", 1, 5), False)
        self.assertEqual(d.free("x"), 1)

    def test_hold_validation_before_any_effect(self):
        d, c = mk({"x": 5})
        bad = [("", "x", 1, 1), (None, "x", 1, 1), ("h", "", 1, 1), ("h", None, 1, 1), ("h", "x", 0, 1), ("h", "x", True, 1),
               ("h", "x", 1.0, 1), ("h", "x", 1, 0), ("h", "x", 1, -2), ("h", "x", 1, True), ("h", "x", 1, None),
               ("h", "x", 1, float("nan")), ("h", "x", 1, "5")]
        for a in bad:
            with self.assertRaises(ValueError, msg=repr(a)):
                d.hold(*a)
        self.assertEqual(d.free("x"), 5)

    def test_exact_fit(self):
        d, c = mk({"x": 4})
        self.assertIs(d.hold("h", "x", 4, 1), True)
        self.assertIs(d.hold("h2", "x", 1, 1), False)


class G_repeat_calls(unittest.TestCase):
    def test_identical_hold_is_true_and_holds_nothing_extra(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 2, 10)
        self.assertIs(d.hold("h", "x", 2, 10), True)
        self.assertEqual(d.free("x"), 3)

    def test_identical_retry_does_not_extend(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 2, 10)
        c.t = 8
        d.hold("h", "x", 2, 10)
        c.t = 10
        self.assertEqual(d.free("x"), 5)

    def test_different_args_raise_and_change_nothing(self):
        d, c = mk({"x": 5, "y": 5})
        d.hold("h", "x", 2, 10)
        for ev, q in (("x", 3), ("y", 2), ("y", 1)):
            with self.assertRaises(ValueError):
                d.hold("h", ev, q, 10)
        self.assertEqual((d.free("x"), d.free("y")), (3, 5))

    def test_confirmed_id_is_sticky(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 2, 10)
        d.confirm("h")
        c.t = 1000
        self.assertIs(d.hold("h", "x", 2, 10), True)
        with self.assertRaises(ValueError):
            d.hold("h", "x", 1, 10)
        self.assertEqual(d.free("x"), 3)
        self.assertIs(d.confirm("h"), True)
        self.assertEqual(d.free("x"), 3)

    def test_reuse_after_cancel_or_expiry_is_new(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 2, 10)
        d.cancel("h")
        self.assertIs(d.hold("h", "x", 4, 10), True)
        self.assertEqual(d.free("x"), 1)
        c.t = 10
        self.assertIs(d.hold("h", "x", 1, 10), True)
        self.assertEqual(d.free("x"), 4)

    def test_double_confirm_true_double_cancel_false(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 2, 10)
        self.assertIs(d.confirm("h"), True)
        self.assertIs(d.confirm("h"), True)
        d.hold("g", "x", 1, 10)
        self.assertIs(d.cancel("g"), True)
        self.assertIs(d.cancel("g"), False)
        self.assertIs(d.confirm("g"), False)


class G_effect_once(unittest.TestCase):
    # The contract states notify is not called for a call that returns False or raises ValueError, and that it is called
    # after a state change. It is silent about repeated calls that return True without changing anything. These tests assert
    # the reading "a repeat or no-op call emits nothing" (one notification per real state change).
    def test_identical_hold_retry_emits_nothing(self):
        seen = []
        d, c = mk({"x": 5}, notify=seen.append)
        d.hold("h", "x", 2, 10)
        d.hold("h", "x", 2, 10)
        d.hold("h", "x", 2, 10)
        self.assertEqual(seen, [{"kind": "held", "hold_id": "h", "event": "x", "qty": 2}])

    def test_repeat_confirm_emits_nothing(self):
        seen = []
        d, c = mk({"x": 5}, notify=seen.append)
        d.hold("h", "x", 2, 10)
        d.confirm("h")
        d.confirm("h")
        c.t = 500
        d.confirm("h")
        self.assertEqual([e["kind"] for e in seen], ["held", "confirmed"])

    def test_confirmed_hold_retry_after_time_emits_nothing(self):
        seen = []
        d, c = mk({"x": 5}, notify=seen.append)
        d.hold("h", "x", 2, 10)
        d.confirm("h")
        c.t = 1000
        self.assertIs(d.hold("h", "x", 2, 10), True)
        self.assertEqual(len(seen), 2)

    def test_double_cancel_emits_once(self):
        seen = []
        d, c = mk({"x": 5}, notify=seen.append)
        d.hold("h", "x", 2, 10)
        d.cancel("h")
        d.cancel("h")
        self.assertEqual([e["kind"] for e in seen], ["held", "cancelled"])

    def test_rejected_and_false_calls_emit_nothing(self):
        seen = []
        d, c = mk({"x": 1}, notify=seen.append)
        d.hold("h", "x", 5, 10)
        with self.assertRaises(ValueError):
            d.hold("h", "x", 0, 10)
        d.confirm("zz")
        d.cancel("zz")
        d.confirm(None)
        self.assertEqual(seen, [])
        d.hold("g", "x", 1, 10)
        with self.assertRaises(ValueError):
            d.hold("g", "x", 2, 10)
        d.confirm("g")
        d.cancel("g")
        self.assertEqual([e["kind"] for e in seen], ["held", "confirmed"])

    def test_expiry_then_new_hold_is_a_new_effect(self):
        seen = []
        d, c = mk({"x": 5}, notify=seen.append)
        d.hold("h", "x", 2, 10)
        c.t = 10
        self.assertIs(d.confirm("h"), False)
        d.hold("h", "x", 2, 10)
        self.assertEqual([e["kind"] for e in seen], ["held", "held"])

    def test_notification_sees_state_already_changed(self):
        box = {}

        def notify(ev):
            box[ev["kind"]] = (d.free("x"),)

        d, c = mk({"x": 5}, notify=notify)
        d.hold("h", "x", 2, 10)
        d.confirm("h")
        d.hold("g", "x", 1, 10)
        d.cancel("g")
        self.assertEqual(box["held"], (2,))
        self.assertEqual(box["confirmed"], (3,))
        self.assertEqual(box["cancelled"], (3,))


class G_failure_injection(unittest.TestCase):
    def test_hold_failure_leaves_no_trace(self):
        def notify(ev):
            raise RuntimeError("boom")

        d, c = mk({"x": 5}, notify=notify)
        with self.assertRaises(RuntimeError):
            d.hold("h", "x", 3, 10)
        self.assertEqual(d.free("x"), 5)
        self.assertIs(d.confirm("h"), False)
        self.assertIs(d.cancel("h"), False)

    def test_exception_identity_propagates(self):
        err = KeyError("k")

        def notify(ev):
            raise err

        d, c = mk({"x": 5}, notify=notify)
        with self.assertRaises(KeyError) as cm:
            d.hold("h", "x", 1, 10)
        self.assertIs(cm.exception, err)

    def test_confirm_failure_then_expiry_uses_monotonic_time(self):
        fail = [True]

        def notify(ev):
            if fail[0] and ev["kind"] == "confirmed":
                raise RuntimeError("boom")

        d, c = mk({"x": 5}, notify=notify)
        d.hold("h", "x", 2, 10)
        c.t = 9
        with self.assertRaises(RuntimeError):
            d.confirm("h")
        self.assertEqual(d.free("x"), 3)
        c.t = 10
        self.assertEqual(d.free("x"), 5)
        self.assertIs(d.confirm("h"), False)

    def test_confirm_failure_can_retry_before_expiry(self):
        fail = [True]

        def notify(ev):
            if fail[0] and ev["kind"] == "confirmed":
                raise RuntimeError("boom")

        d, c = mk({"x": 5}, notify=notify)
        d.hold("h", "x", 2, 10)
        c.t = 9
        with self.assertRaises(RuntimeError):
            d.confirm("h")
        fail[0] = False
        c.t = 9.5
        self.assertIs(d.confirm("h"), True)
        c.t = 10
        self.assertEqual(d.free("x"), 3)

    def test_cancel_failure_keeps_the_hold_active(self):
        fail = [False]

        def notify(ev):
            if fail[0] and ev["kind"] == "cancelled":
                raise RuntimeError("boom")

        d, c = mk({"x": 5}, notify=notify)
        d.hold("h", "x", 2, 10)
        fail[0] = True
        with self.assertRaises(RuntimeError):
            d.cancel("h")
        self.assertEqual(d.free("x"), 3)
        fail[0] = False
        self.assertIs(d.cancel("h"), True)
        self.assertEqual(d.free("x"), 5)

    def test_failure_on_new_hold_keeps_an_expired_predecessor_irrelevant(self):
        boom = [False]

        def notify(ev):
            if boom[0]:
                raise RuntimeError("boom")

        d, c = mk({"x": 5}, notify=notify)
        d.hold("h", "x", 2, 10)
        c.t = 10
        boom[0] = True
        with self.assertRaises(RuntimeError):
            d.hold("h", "x", 1, 10)
        self.assertEqual(d.free("x"), 5)
        self.assertIs(d.confirm("h"), False)
        boom[0] = False
        self.assertIs(d.hold("h", "x", 5, 10), True)

    def test_failure_then_others_see_full_seats(self):
        n = [0]

        def notify(ev):
            n[0] += 1
            if n[0] == 1:
                raise RuntimeError("boom")

        d, c = mk({"x": 4}, notify=notify)
        with self.assertRaises(RuntimeError):
            d.hold("h", "x", 4, 10)
        self.assertIs(d.hold("g", "x", 4, 10), True)

    def test_random_failure_injection_keeps_free_consistent(self):
        rnd = random.Random(20261105)
        for _ in range(60):
            fail = [None]

            def notify(ev, fail=fail):
                if fail[0]:
                    raise RuntimeError("x")

            d, c = mk({"x": 6, "y": 6}, notify=notify)
            held = {"x": 0, "y": 0}
            for i in range(12):
                ev = rnd.choice("xy")
                q = rnd.randint(1, 3)
                fail[0] = rnd.random() < 0.4
                fits = 6 - held[ev] >= q
                try:
                    ok = d.hold(f"h{i}", ev, q, 1000)
                except RuntimeError:
                    self.assertTrue(fits and fail[0])
                    ok = None
                self.assertEqual(ok is True, fits and not fail[0])
                if ok:
                    held[ev] += q
                self.assertEqual((d.free("x"), d.free("y")), (6 - held["x"], 6 - held["y"]))


class G_expiry_boundaries(unittest.TestCase):
    def test_end_is_exclusive(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 5, 10)
        c.t = 9.999
        self.assertEqual(d.free("x"), 0)
        self.assertIs(d.confirm("h"), True)

    def test_expired_at_exact_instant(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 5, 10)
        c.t = 10
        self.assertEqual(d.free("x"), 5)
        self.assertIs(d.confirm("h"), False)
        self.assertIs(d.cancel("h"), False)
        self.assertIs(d.hold("g", "x", 5, 1), True)

    def test_confirmed_never_expires(self):
        d, c = mk({"x": 5})
        d.hold("h", "x", 3, 10)
        d.confirm("h")
        c.t = 10 ** 6
        self.assertEqual(d.free("x"), 2)
        self.assertIs(d.hold("g", "x", 3, 5), False)

    def test_time_taken_at_call(self):
        d, c = mk({"x": 5})
        c.t = 100
        d.hold("h", "x", 1, 5)
        c.t = 104.9
        self.assertEqual(d.free("x"), 4)
        c.t = 105
        self.assertEqual(d.free("x"), 5)

    def test_expiry_frees_only_the_expired_one(self):
        d, c = mk({"x": 10})
        d.hold("a", "x", 3, 5)
        d.hold("b", "x", 4, 50)
        c.t = 5
        self.assertEqual(d.free("x"), 6)
        self.assertIs(d.hold("c", "x", 6, 5), True)
        self.assertIs(d.hold("d", "x", 1, 5), False)


class Model:
    def __init__(self):
        self.seats, self.h, self.log = {}, {}, []

    def live(self, r, t):
        return r["st"] == "c" or (r["st"] == "h" and t < r["exp"])

    def free(self, e, t):
        return self.seats.get(e, 0) - sum(r["q"] for r in self.h.values() if r["e"] == e and self.live(r, t))

    def hold(self, i, e, q, ttl, t):
        r = self.h.get(i)
        if r and self.live(r, t):
            if (r["e"], r["q"]) == (e, q):
                return True
            raise ValueError
        if self.free(e, t) < q:
            return False
        self.h[i] = {"e": e, "q": q, "exp": t + ttl, "st": "h"}
        self.log.append(("held", i))
        return True

    def confirm(self, i, t):
        r = self.h.get(i)
        if not r:
            return False
        if r["st"] == "c":
            return True
        if r["st"] == "h" and t < r["exp"]:
            r["st"] = "c"
            self.log.append(("confirmed", i))
            return True
        return False

    def cancel(self, i, t):
        r = self.h.get(i)
        if r and r["st"] == "h" and t < r["exp"]:
            r["st"] = "x"
            self.log.append(("cancelled", i))
            return True
        return False


class G_model_random(unittest.TestCase):
    def test_random_sequences_match_reference_model_including_notifications(self):
        rnd = random.Random(20261106)
        for seq in range(400):
            seen = []
            d, c = mk(notify=lambda e, s=seen: s.append((e["kind"], e["hold_id"])))
            m = Model()
            evs = ["x", "y", "z"]
            for e in evs:
                q = rnd.randint(1, 8)
                d.add_seats(e, q)
                m.seats[e] = q
            for step in range(45):
                op = rnd.choice(["hold", "hold", "hold", "confirm", "cancel", "tick", "tick", "add", "free"])
                i = f"h{rnd.randint(0, 6)}"
                if op == "hold":
                    e, q, ttl = rnd.choice(evs), rnd.randint(1, 4), rnd.choice([1, 2, 3, 5, 8])
                    try:
                        exp = m.hold(i, e, q, ttl, c.t)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            d.hold(i, e, q, ttl)
                    else:
                        self.assertIs(d.hold(i, e, q, ttl), exp, msg=(seq, step, op))
                elif op == "confirm":
                    self.assertIs(d.confirm(i), m.confirm(i, c.t), msg=(seq, step, op))
                elif op == "cancel":
                    self.assertIs(d.cancel(i), m.cancel(i, c.t), msg=(seq, step, op))
                elif op == "tick":
                    c.t += rnd.choice([0, 1, 1, 2, 3])
                elif op == "add":
                    e, q = rnd.choice(evs), rnd.randint(1, 3)
                    d.add_seats(e, q)
                    m.seats[e] += q
                for e in evs:
                    self.assertEqual(d.free(e), m.free(e, c.t), msg=(seq, step, op, e))
                self.assertEqual(seen, m.log, msg=(seq, step, op))


class G_concurrency_v8(unittest.TestCase):
    def test_never_oversells_last_seats(self):
        for _ in range(20):
            d = TicketDesk(lambda: 0.0)
            d.add_seats("x", 7)
            out = []
            b = threading.Barrier(24)

            def w(i):
                b.wait()
                out.append(d.hold(f"h{i}", "x", 1, 100))

            ts = [threading.Thread(target=w, args=(i,)) for i in range(24)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(sum(out), 7)
            self.assertEqual(d.free("x"), 0)

    def test_same_hold_id_concurrently_holds_once_and_notifies_once(self):
        seen = []
        lock = threading.Lock()

        def notify(e):
            with lock:
                seen.append(e)

        d = TicketDesk(lambda: 0.0, notify=notify)
        d.add_seats("x", 10)
        res = []
        b = threading.Barrier(12)

        def w():
            b.wait()
            res.append(d.hold("same", "x", 4, 100))

        ts = [threading.Thread(target=w) for _ in range(12)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(res))
        self.assertEqual(d.free("x"), 6)
        self.assertEqual(len(seen), 1)

    def test_confirm_and_cancel_race_has_one_winner_and_one_notification(self):
        for _ in range(30):
            seen = []
            lock = threading.Lock()

            def notify(e):
                with lock:
                    seen.append(e["kind"])

            d = TicketDesk(lambda: 0.0, notify=notify)
            d.add_seats("x", 3)
            d.hold("h", "x", 3, 100)
            r = {}
            b = threading.Barrier(2)

            def w(name, fn):
                b.wait()
                r[name] = fn("h")

            ts = [threading.Thread(target=w, args=("c", d.confirm)), threading.Thread(target=w, args=("x", d.cancel))]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertNotEqual(r["c"], r["x"])
            self.assertEqual(len(seen), 2)
            self.assertEqual(d.free("x"), 0 if r["c"] else 3)


if __name__ == "__main__":
    unittest.main()
