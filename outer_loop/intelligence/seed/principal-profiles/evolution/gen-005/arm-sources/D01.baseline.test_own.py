import math
import random
import threading
import unittest

from tickets import TicketDesk


class Clk:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def mk(seats=10, notify=None):
    c = Clk()
    d = TicketDesk(clock=c, notify=notify)
    if seats:
        d.add_seats("e", seats)
    return d, c


class Seats(unittest.TestCase):
    def test_add_free(self):
        d, _ = mk(0)
        self.assertEqual(d.free("e"), 0)
        d.add_seats("e", 3); d.add_seats("e", 4)
        self.assertEqual(d.free("e"), 7)
        self.assertEqual(d.free("nope"), 0)
        self.assertEqual(d.free(None), 0)

    def test_add_invalid(self):
        d, _ = mk(5)
        for e, q in [("", 1), (None, 1), (1, 1), ("e", 0), ("e", -1), ("e", True), ("e", 1.0), ("e", "1")]:
            with self.assertRaises(ValueError, msg=(e, q)):
                d.add_seats(e, q)
        self.assertEqual(d.free("e"), 5)


class Hold(unittest.TestCase):
    def test_boundary_qty_equals_free(self):
        d, _ = mk(5)
        self.assertTrue(d.hold("a", "e", 5, 10))
        self.assertEqual(d.free("e"), 0)
        self.assertFalse(d.hold("b", "e", 1, 10))
        d2, _ = mk(5)
        self.assertFalse(d2.hold("a", "e", 6, 10))
        self.assertEqual(d2.free("e"), 5)

    def test_unknown_event_false(self):
        d, _ = mk(5)
        self.assertFalse(d.hold("a", "zzz", 1, 10))
        self.assertEqual(d.free("zzz"), 0)

    def test_invalid_args(self):
        d, _ = mk(5)
        bad = [("", "e", 1, 1), (1, "e", 1, 1), ("a", "", 1, 1), ("a", 1, 1, 1), ("a", "e", 0, 1),
               ("a", "e", True, 1), ("a", "e", 1.0, 1), ("a", "e", 1, 0), ("a", "e", 1, -1),
               ("a", "e", 1, True), ("a", "e", 1, math.nan), ("a", "e", 1, "5"), ("a", "e", 1, None)]
        for args in bad:
            with self.assertRaises(ValueError, msg=args):
                d.hold(*args)
        self.assertEqual(d.free("e"), 5)

    def test_ttl_float_int_inf(self):
        d, c = mk(5)
        self.assertTrue(d.hold("a", "e", 1, 0.5))
        self.assertTrue(d.hold("b", "e", 1, math.inf))
        c.t += 1e9
        self.assertEqual(d.free("e"), 4)

    def test_tiny_ttl_rejected(self):
        d, c = mk(5)
        c.t = 1e9
        with self.assertRaises(ValueError):
            d.hold("a", "e", 1, 1e-300)
        self.assertEqual(d.free("e"), 5)

    def test_repeat(self):
        d, c = mk(5)
        self.assertTrue(d.hold("a", "e", 2, 10))
        self.assertTrue(d.hold("a", "e", 2, 10))
        self.assertEqual(d.free("e"), 3)
        for args in [("a", "e", 3, 10), ("a", "f", 2, 10)]:
            with self.assertRaises(ValueError):
                d.hold(*args)
        self.assertEqual(d.free("e"), 3)
        # repeat does not extend the ttl
        c.t += 5
        self.assertTrue(d.hold("a", "e", 2, 10))
        c.t += 5
        self.assertEqual(d.free("e"), 5)

    def test_repeat_when_full_still_true(self):
        d, _ = mk(2)
        d.hold("a", "e", 2, 10)
        self.assertTrue(d.hold("a", "e", 2, 10))

    def test_repeat_invalid_ttl_still_value_error(self):
        d, _ = mk(2)
        d.hold("a", "e", 1, 10)
        with self.assertRaises(ValueError):
            d.hold("a", "e", 1, 0)

    def test_confirmed_held_again(self):
        d, c = mk(5)
        d.hold("a", "e", 2, 10); d.confirm("a")
        self.assertTrue(d.hold("a", "e", 2, 10))
        self.assertEqual(d.free("e"), 3)
        with self.assertRaises(ValueError):
            d.hold("a", "e", 1, 10)
        with self.assertRaises(ValueError):
            d.hold("a", "f", 2, 10)
        c.t += 1000
        self.assertEqual(d.free("e"), 3)

    def test_rehold_after_expiry_or_cancel(self):
        d, c = mk(2)
        d.hold("a", "e", 2, 10)
        c.t += 10
        self.assertTrue(d.hold("a", "e", 1, 10))  # different qty ok: new hold
        self.assertTrue(d.cancel("a"))
        self.assertTrue(d.hold("a", "e", 2, 10))
        self.assertEqual(d.free("e"), 0)


class ExpiryE1(unittest.TestCase):
    def test_exclusive_end(self):
        d, c = mk(3)
        t = c.t
        d.hold("a", "e", 3, 10)
        c.t = t + 9.999
        self.assertEqual(d.free("e"), 0)
        c.t = t + 10
        self.assertEqual(d.free("e"), 3)
        self.assertFalse(d.confirm("a"))
        self.assertFalse(d.cancel("a"))
        self.assertEqual(d.free("e"), 3)

    def test_confirm_at_last_instant_ok(self):
        d, c = mk(3)
        t = c.t
        d.hold("a", "e", 3, 10)
        c.t = t + 9.999
        self.assertTrue(d.confirm("a"))
        c.t = t + 10000
        self.assertEqual(d.free("e"), 0)

    def test_expired_seat_reusable_at_boundary(self):
        d, c = mk(1)
        d.hold("a", "e", 1, 5)
        c.t += 5
        self.assertTrue(d.hold("b", "e", 1, 5))

    def test_no_resurrection_when_clock_goes_back(self):
        d, c = mk(1)
        d.hold("a", "e", 1, 5)
        c.t += 6
        self.assertEqual(d.free("e"), 1)
        c.t -= 6
        self.assertFalse(d.confirm("a"))
        self.assertEqual(d.free("e"), 1)

    def test_expired_hold_not_conflict_for_notify(self):
        ev = []
        d, c = mk(1, ev.append)
        d.hold("a", "e", 1, 5); c.t += 5
        ev.clear()
        self.assertFalse(d.confirm("a"))
        self.assertFalse(d.cancel("a"))
        self.assertEqual(ev, [])


class ConfirmCancel(unittest.TestCase):
    def test_confirm(self):
        d, _ = mk(3)
        d.hold("a", "e", 2, 10)
        self.assertTrue(d.confirm("a"))
        self.assertTrue(d.confirm("a"))
        self.assertEqual(d.free("e"), 1)
        self.assertFalse(d.confirm("zz"))
        self.assertFalse(d.cancel("a"))  # confirmed cannot be cancelled
        self.assertEqual(d.free("e"), 1)

    def test_nonstr_ids(self):
        d, _ = mk(3)
        d.hold("a", "e", 1, 10)
        for bad in [None, 1, 1.5, b"a", ["a"], {"a"}, ("a",), object(), True]:
            self.assertFalse(d.confirm(bad), bad)
            self.assertFalse(d.cancel(bad), bad)
        self.assertEqual(d.free("e"), 2)
        self.assertFalse(d.confirm("")); self.assertFalse(d.cancel(""))

    def test_cancel(self):
        d, _ = mk(3)
        d.hold("a", "e", 2, 10)
        self.assertTrue(d.cancel("a"))
        self.assertEqual(d.free("e"), 3)
        self.assertFalse(d.cancel("a"))
        self.assertFalse(d.confirm("a"))
        self.assertFalse(d.cancel("zz"))


class NotifyE2(unittest.TestCase):
    def test_events_and_free_inside(self):
        seen = []
        box = {}

        def n(ev):
            seen.append((ev, box["d"].free("e")))

        d, _ = mk(5, n); box["d"] = d
        d.hold("a", "e", 2, 10)
        d.confirm("a"); d.confirm("a")
        d.hold("b", "e", 1, 10)
        d.cancel("b")
        self.assertEqual(seen, [
            ({"kind": "held", "hold_id": "a", "event": "e", "qty": 2}, 3),
            ({"kind": "confirmed", "hold_id": "a", "event": "e", "qty": 2}, 3),
            ({"kind": "held", "hold_id": "b", "event": "e", "qty": 1}, 2),
            ({"kind": "cancelled", "hold_id": "b", "event": "e", "qty": 1}, 3),
        ])

    def test_not_called_on_false_or_error_or_repeat(self):
        ev = []
        d, _ = mk(2, ev.append)
        d.hold("a", "e", 2, 10); ev.clear()
        d.hold("a", "e", 2, 10)           # repeat
        d.hold("b", "e", 1, 10)           # False
        d.confirm("zz"); d.cancel("zz"); d.confirm(1)
        with self.assertRaises(ValueError): d.hold("a", "e", 1, 10)
        with self.assertRaises(ValueError): d.hold("", "e", 1, 10)
        with self.assertRaises(ValueError): d.add_seats("e", 0)
        self.assertEqual(ev, [])

    def test_raise_rolls_back(self):
        class Boom(Exception): pass
        mode = {"fail": None}

        def n(ev):
            if mode["fail"] == ev["kind"]:
                raise Boom("x")

        d, c = mk(5, n)
        mode["fail"] = "held"
        with self.assertRaises(Boom):
            d.hold("a", "e", 2, 10)
        self.assertEqual(d.free("e"), 5)
        self.assertFalse(d.confirm("a")); self.assertFalse(d.cancel("a"))
        mode["fail"] = None
        self.assertTrue(d.hold("a", "e", 4, 10))  # id is free: different qty OK

        mode["fail"] = "confirmed"
        with self.assertRaises(Boom):
            d.confirm("a")
        self.assertEqual(d.free("e"), 1)
        c.t += 10
        self.assertEqual(d.free("e"), 5)  # still only a plain hold: it expired
        mode["fail"] = None
        d.hold("a", "e", 4, 10)
        mode["fail"] = "cancelled"
        with self.assertRaises(Boom):
            d.cancel("a")
        self.assertEqual(d.free("e"), 1)
        mode["fail"] = None
        self.assertTrue(d.confirm("a"))  # hold survived intact

    def test_exception_identity(self):
        err = RuntimeError("same")

        def n(ev): raise err
        d, _ = mk(1, n)
        try:
            d.hold("a", "e", 1, 1)
        except RuntimeError as e:
            self.assertIs(e, err)
        else:
            self.fail()

    def test_baseexception_rolls_back(self):
        def n(ev): raise KeyboardInterrupt
        d, _ = mk(1, n)
        with self.assertRaises(KeyboardInterrupt):
            d.hold("a", "e", 1, 1)
        self.assertEqual(d.free("e"), 1)

    def test_nested_mutation_in_notify_rolled_back(self):
        box = {}

        def n(ev):
            if ev["hold_id"] == "a":
                box["d"].add_seats("e", 100)
                box["d"].hold("inner", "e", 1, 10)
                raise RuntimeError

        d, _ = mk(2, n); box["d"] = d
        with self.assertRaises(RuntimeError):
            d.hold("a", "e", 1, 10)
        self.assertEqual(d.free("e"), 2)
        self.assertFalse(d.confirm("inner"))

    def test_bad_notify(self):
        with self.assertRaises(TypeError):
            TicketDesk(notify=5)

    def test_clock_raises_no_change(self):
        class C:
            ok = True
            def __call__(self):
                if not self.ok: raise RuntimeError
                return 0.0
        c = C(); d = TicketDesk(clock=c); d.add_seats("e", 2)
        d.hold("a", "e", 1, 1)
        c.ok = False
        with self.assertRaises(RuntimeError): d.hold("b", "e", 1, 1)
        c.ok = True
        self.assertEqual(d.free("e"), 1)


class Concurrency(unittest.TestCase):
    def run_threads(self, fns):
        errs = []

        def w(f):
            try: f()
            except BaseException as e: errs.append(e)
        ts = [threading.Thread(target=w, args=(f,)) for f in fns]
        for t in ts: t.start()
        for t in ts: t.join()
        self.assertEqual(errs, [])

    def test_no_oversell_distinct_ids(self):
        d = TicketDesk(); d.add_seats("e", 50)
        res = []
        bar = threading.Barrier(200)

        def f(i):
            bar.wait(); res.append(d.hold("h%d" % i, "e", 1, 60))
        self.run_threads([lambda i=i: f(i) for i in range(200)])
        self.assertEqual(sum(res), 50)
        self.assertEqual(d.free("e"), 0)

    def test_same_id_race(self):
        d = TicketDesk(); d.add_seats("e", 10)
        res = []
        bar = threading.Barrier(64)

        def f():
            bar.wait(); res.append(d.hold("same", "e", 3, 60))
        self.run_threads([f] * 64)
        self.assertTrue(all(res))
        self.assertEqual(d.free("e"), 7)

    def test_confirm_cancel_race_exactly_one_wins(self):
        for _ in range(100):
            d = TicketDesk(); d.add_seats("e", 1); d.hold("a", "e", 1, 60)
            r = {}
            bar = threading.Barrier(2)

            def c1(): bar.wait(); r["c"] = d.confirm("a")
            def c2(): bar.wait(); r["x"] = d.cancel("a")
            self.run_threads([c1, c2])
            if r["c"]:
                self.assertFalse(r["x"]); self.assertEqual(d.free("e"), 0)
            else:
                self.assertTrue(r["x"]); self.assertEqual(d.free("e"), 1)

    def test_mixed_stress_invariant_with_notify(self):
        total = 20
        events = []
        lk = threading.Lock()
        box = {}

        def n(ev):
            f = box["d"].free("e")
            assert 0 <= f <= total, f
            with lk: events.append(ev["kind"])
        d = TicketDesk(notify=n); box["d"] = d
        d.add_seats("e", total)
        confirmed = set()

        def worker(seed):
            rnd = random.Random(seed)
            for _ in range(300):
                hid = "h%d" % rnd.randrange(30)
                op = rnd.random()
                if op < .5: d.hold(hid, "e", 1, rnd.choice([0.001, 0.01, 5]))
                elif op < .75:
                    if d.confirm(hid):
                        with lk: confirmed.add(hid)
                elif op < .9: d.cancel(hid)
                else:
                    f = d.free("e"); assert 0 <= f <= total
        # same id may have differing qty? always qty 1, so no ValueError
        self.run_threads([lambda s=s: worker(s) for s in range(16)])
        f = d.free("e")
        self.assertTrue(0 <= f <= total)
        # every confirmed id still counts: confirmed seats never lost
        self.assertLessEqual(len(confirmed), total - f)
        for h in confirmed:
            self.assertTrue(d.confirm(h))

    def test_concurrent_confirmed_never_lost_with_fake_clock(self):
        c = Clk(0.0); d = TicketDesk(clock=c); d.add_seats("e", 30)
        ok = []

        def f(i):
            if d.hold("h%d" % i, "e", 1, 5) and d.confirm("h%d" % i): ok.append(i)
        self.run_threads([lambda i=i: f(i) for i in range(60)])
        c.t = 1e6
        self.assertEqual(len(ok), 30)
        self.assertEqual(d.free("e"), 0)


if __name__ == "__main__":
    unittest.main()
