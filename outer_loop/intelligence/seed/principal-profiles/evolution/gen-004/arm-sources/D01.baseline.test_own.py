import sys
import threading
import unittest

from inventory import Inventory


class Clk:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def make(audit=None, t=100.0, **stock):
    c = Clk(t)
    inv = Inventory(clock=c, audit=audit)
    for s, q in stock.items():
        inv.add_stock(s, q)
    return inv, c


class Stock(unittest.TestCase):
    def test_add_and_available(self):
        inv, _ = make(a=3)
        inv.add_stock("a", 2)
        self.assertEqual(inv.available("a"), 5)
        self.assertEqual(inv.available("zzz"), 0)
        self.assertEqual(inv.available(None), 0)
        self.assertEqual(inv.available(["x"]), 0)

    def test_add_invalid(self):
        inv, _ = make(a=1)
        for sku, q in [("", 1), (None, 1), (1, 1), ("a", 0), ("a", -1), ("a", True),
                       ("a", 1.0), ("a", "1"), ("a", None)]:
            with self.assertRaises(ValueError, msg=(sku, q)):
                inv.add_stock(sku, q)
        self.assertEqual(inv.available("a"), 1)


class Reserve(unittest.TestCase):
    def test_invalid_args_change_nothing(self):
        inv, _ = make(a=5)
        bad = [("", {"a": 1}, 1), (None, {"a": 1}, 1), (1, {"a": 1}, 1),
               ("o", {}, 1), ("o", None, 1), ("o", [("a", 1)], 1),
               ("o", {"": 1}, 1), ("o", {1: 1}, 1), ("o", {"a": 0}, 1),
               ("o", {"a": -1}, 1), ("o", {"a": True}, 1), ("o", {"a": 1.0}, 1),
               ("o", {"a": 1, "b": 0}, 1),
               ("o", {"a": 1}, 0), ("o", {"a": 1}, -1), ("o", {"a": 1}, True),
               ("o", {"a": 1}, float("nan")), ("o", {"a": 1}, None), ("o", {"a": 1}, "1")]
        for args in bad:
            with self.assertRaises(ValueError, msg=args):
                inv.reserve(*args)
        self.assertEqual(inv.available("a"), 5)
        self.assertFalse(inv.commit("o"))

    def test_all_or_nothing(self):
        inv, _ = make(a=5, b=1)
        self.assertFalse(inv.reserve("o", {"a": 2, "b": 2}, 10))
        self.assertEqual((inv.available("a"), inv.available("b")), (5, 1))
        self.assertFalse(inv.commit("o"))

    def test_boundary_exact_and_one_over(self):
        inv, _ = make(a=5)
        self.assertFalse(inv.reserve("o1", {"a": 6}, 10))
        self.assertTrue(inv.reserve("o2", {"a": 5}, 10))
        self.assertEqual(inv.available("a"), 0)
        self.assertFalse(inv.reserve("o3", {"a": 1}, 10))

    def test_unknown_sku_is_false_not_error(self):
        inv, _ = make(a=5)
        self.assertFalse(inv.reserve("o", {"ghost": 1}, 10))
        self.assertFalse(inv.reserve("o", {"a": 1, "ghost": 1}, 10))
        self.assertEqual(inv.available("a"), 5)

    def test_items_snapshot(self):
        inv, _ = make(a=5)
        it = {"a": 2}
        self.assertTrue(inv.reserve("o", it, 10))
        it["a"] = 5
        self.assertEqual(inv.available("a"), 3)
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))

    def test_ttl_float_and_inf(self):
        inv, c = make(a=2)
        self.assertTrue(inv.reserve("o", {"a": 1}, 0.5))
        c.t = 100.4
        self.assertEqual(inv.available("a"), 1)
        c.t = 100.5
        self.assertEqual(inv.available("a"), 2)
        self.assertTrue(inv.reserve("p", {"a": 1}, float("inf")))
        c.t = 1e12
        self.assertEqual(inv.available("a"), 1)


class Idempotent(unittest.TestCase):
    def test_retry_same_items(self):
        inv, c = make(a=5)
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))
        self.assertEqual(inv.available("a"), 3)

    def test_retry_does_not_extend_ttl(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 2}, 10)
        c.t = 105
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))
        c.t = 110
        self.assertEqual(inv.available("a"), 5)
        self.assertFalse(inv.commit("o"))

    def test_retry_different_items_raises(self):
        inv, _ = make(a=5, b=5)
        inv.reserve("o", {"a": 2}, 10)
        for other in ({"a": 3}, {"a": 2, "b": 1}, {"b": 2}):
            with self.assertRaises(ValueError):
                inv.reserve("o", other, 10)
        self.assertEqual((inv.available("a"), inv.available("b")), (3, 5))

    def test_retry_when_stock_now_short_still_true(self):
        inv, _ = make(a=2)
        inv.reserve("o", {"a": 2}, 10)
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))

    def test_committed_same_and_different(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 2}, 10)
        inv.commit("o")
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))
        with self.assertRaises(ValueError):
            inv.reserve("o", {"a": 1}, 10)
        c.t = 10 ** 6
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))  # committed never expires
        self.assertEqual(inv.available("a"), 3)

    def test_rereserve_after_expiry_and_release(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 2}, 10)
        c.t = 110
        self.assertTrue(inv.reserve("o", {"a": 4}, 10))  # different items ok: new reservation
        self.assertEqual(inv.available("a"), 1)
        self.assertTrue(inv.release("o"))
        self.assertTrue(inv.reserve("o", {"a": 1}, 10))


class CommitRelease(unittest.TestCase):
    def test_commit(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 2}, 10)
        self.assertTrue(inv.commit("o"))
        self.assertTrue(inv.commit("o"))
        self.assertEqual(inv.available("a"), 3)
        c.t = 10 ** 6
        self.assertEqual(inv.available("a"), 3)
        self.assertFalse(inv.release("o"))
        self.assertTrue(inv.commit("o"))

    def test_commit_unknown_nonstr_released(self):
        inv, _ = make(a=5)
        for bad in ("nope", "", None, 1, ["o"], {"o": 1}, b"o"):
            self.assertFalse(inv.commit(bad), bad)
            self.assertFalse(inv.release(bad), bad)
        inv.reserve("o", {"a": 1}, 10)
        inv.release("o")
        self.assertFalse(inv.commit("o"))
        self.assertFalse(inv.release("o"))
        self.assertEqual(inv.available("a"), 5)

    def test_release_frees(self):
        inv, _ = make(a=5)
        inv.reserve("o", {"a": 5}, 10)
        self.assertEqual(inv.available("a"), 0)
        self.assertTrue(inv.release("o"))
        self.assertEqual(inv.available("a"), 5)


class Expiry(unittest.TestCase):
    """E1: end is exclusive."""

    def test_boundaries(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 3}, 10)
        c.t = 100
        self.assertEqual(inv.available("a"), 2)
        c.t = 109.999
        self.assertEqual(inv.available("a"), 2)
        c.t = 110  # exactly t + ttl
        self.assertEqual(inv.available("a"), 5)
        self.assertFalse(inv.commit("o"))
        self.assertFalse(inv.release("o"))

    def test_commit_last_instant_ok(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 3}, 10)
        c.t = 109.999
        self.assertTrue(inv.commit("o"))
        c.t = 110
        self.assertEqual(inv.available("a"), 2)

    def test_release_at_expiry_false(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 3}, 10)
        c.t = 110
        self.assertFalse(inv.release("o"))

    def test_expired_units_reusable_at_boundary(self):
        inv, c = make(a=1)
        inv.reserve("o1", {"a": 1}, 10)
        c.t = 110
        self.assertTrue(inv.reserve("o2", {"a": 1}, 10))
        self.assertFalse(inv.commit("o1"))
        self.assertTrue(inv.commit("o2"))

    def test_available_has_no_side_effect_on_active(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 3}, 10)
        for _ in range(3):
            self.assertEqual(inv.available("a"), 2)

    def test_clock_regression_and_bad_clock_fail_closed(self):
        inv, c = make(a=5)
        inv.reserve("o", {"a": 3}, 10)
        c.t = 50  # went backwards: still held, but cannot be committed
        self.assertEqual(inv.available("a"), 2)
        self.assertFalse(inv.commit("o"))
        self.assertFalse(inv.release("o"))
        c.t = 101
        self.assertTrue(inv.commit("o"))
        inv2, c2 = make(a=5)
        inv2.reserve("o", {"a": 3}, 10)
        c2.t = float("nan")
        self.assertEqual(inv2.available("a"), 2)
        self.assertFalse(inv2.commit("o"))
        with self.assertRaises(RuntimeError):
            inv2.reserve("p", {"a": 1}, 10)
        c2.t = 101
        self.assertTrue(inv2.commit("o"))


class Audit(unittest.TestCase):
    """E2."""

    def test_called_per_line_in_order_after_hold(self):
        seen = []
        holder = {}

        def audit(rec):
            seen.append((rec, holder["inv"].available(rec["sku"])))

        inv, _ = make(audit=audit, a=5, b=5, c=5)
        holder["inv"] = inv
        self.assertTrue(inv.reserve("o", {"b": 2, "a": 1, "c": 3}, 10))
        self.assertEqual([s[0] for s in seen], [
            {"order_id": "o", "sku": "b", "qty": 2},
            {"order_id": "o", "sku": "a", "qty": 1},
            {"order_id": "o", "sku": "c", "qty": 3}])
        self.assertEqual([s[1] for s in seen], [3, 4, 2])  # already held when called

    def test_not_called_on_false_value_error_or_retry(self):
        calls = []
        inv, _ = make(audit=calls.append, a=1)
        self.assertFalse(inv.reserve("o", {"a": 2}, 10))
        with self.assertRaises(ValueError):
            inv.reserve("o", {"a": 0}, 10)
        self.assertEqual(calls, [])
        inv.reserve("p", {"a": 1}, 10)
        n = len(calls)
        inv.reserve("p", {"a": 1}, 10)
        self.assertEqual(len(calls), n)

    def test_raise_leaves_no_trace(self):
        class Boom(Exception):
            pass

        state = {"n": 0}

        def audit(rec):
            state["n"] += 1
            if state["n"] == 2:
                raise Boom("x")

        inv, _ = make(audit=audit, a=5, b=5)
        with self.assertRaises(Boom) as cm:
            inv.reserve("o", {"a": 1, "b": 1}, 10)
        self.assertEqual(str(cm.exception), "x")
        self.assertEqual((inv.available("a"), inv.available("b")), (5, 5))
        self.assertFalse(inv.commit("o"))
        self.assertFalse(inv.release("o"))
        self.assertTrue(inv.reserve("o", {"a": 1, "b": 1}, 10))
        self.assertEqual((inv.available("a"), inv.available("b")), (4, 4))

    def test_raise_after_earlier_expired_reservation_of_same_id(self):
        def audit(rec):
            raise RuntimeError("no")

        inv, c = make(audit=None, a=5)
        inv.reserve("o", {"a": 2}, 10)
        inv._audit = audit
        c.t = 110
        with self.assertRaises(RuntimeError):
            inv.reserve("o", {"a": 2}, 10)
        self.assertEqual(inv.available("a"), 5)
        self.assertFalse(inv.commit("o"))

    def test_raise_keeps_other_orders_and_active_same_id_untouched(self):
        def audit(rec):
            if rec["order_id"] == "bad":
                raise KeyError("k")

        inv, _ = make(audit=audit, a=5)
        inv.reserve("good", {"a": 2}, 10)
        with self.assertRaises(KeyError):
            inv.reserve("bad", {"a": 1}, 10)
        self.assertEqual(inv.available("a"), 3)
        self.assertTrue(inv.commit("good"))


class Concurrency(unittest.TestCase):
    def setUp(self):
        # Force very frequent thread switches so unlocked check-then-act races show up.
        self._si = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)

    def tearDown(self):
        sys.setswitchinterval(self._si)

    def _run(self, fn, n):
        errs = []
        barrier = threading.Barrier(n)

        def w(i):
            try:
                barrier.wait()
                fn(i)
            except BaseException as e:  # noqa
                errs.append(e)

        ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errs, [])

    def test_no_oversell_single_sku(self):
        for _ in range(40):
            inv = Inventory()
            inv.add_stock("a", 10)
            res = []
            self._run(lambda i: res.append(inv.reserve("o%d" % i, {"a": 1}, 60)), 64)
            self.assertEqual(sum(res), 10)
            self.assertEqual(inv.available("a"), 0)

    def test_all_or_nothing_multi_sku_contention(self):
        inv = Inventory()
        inv.add_stock("a", 7)
        inv.add_stock("b", 5)
        res = {}
        # half the orders ask {a,b}, half ask {b,a} (different dict order)
        def f(i):
            items = {"a": 1, "b": 1} if i % 2 else {"b": 1, "a": 1}
            res[i] = inv.reserve("o%d" % i, items, 60)
        self._run(f, 40)
        self.assertEqual(sum(res.values()), 5)
        self.assertEqual((inv.available("a"), inv.available("b")), (2, 0))

    def test_same_order_id_retries_hold_once(self):
        inv = Inventory()
        inv.add_stock("a", 10)
        res = []
        self._run(lambda i: res.append(inv.reserve("same", {"a": 4}, 60)), 32)
        self.assertTrue(all(res))
        self.assertEqual(inv.available("a"), 6)

    def test_mixed_reserve_commit_release_conserves_units(self):
        inv = Inventory()
        inv.add_stock("a", 50)
        committed = []

        def f(i):
            oid = "o%d" % i
            if inv.reserve(oid, {"a": 1}, 60):
                if i % 3 == 0:
                    self.assertTrue(inv.commit(oid))
                    committed.append(oid)
                elif i % 3 == 1:
                    self.assertTrue(inv.release(oid))
        self._run(f, 90)
        self.assertEqual(inv.available("a") + len(committed) + sum(
            1 for i in range(90) if i % 3 == 2 and ("o%d" % i) in inv._active), 50)
        self.assertGreaterEqual(inv.available("a"), 0)

    def test_commit_vs_expiry_race_never_loses_committed_unit(self):
        # threads advance the clock past expiry while committing; whoever commits, units stay consumed
        import itertools
        tick = itertools.count()
        lock = threading.Lock()

        def clock():
            with lock:
                return float(next(tick)) / 10

        inv = Inventory(clock=clock)
        inv.add_stock("a", 20)
        ok = []

        def f(i):
            oid = "o%d" % i
            if inv.reserve(oid, {"a": 1}, 3.0):
                if inv.commit(oid):
                    ok.append(oid)
        self._run(f, 20)
        self.assertEqual(len(set(ok)), len(ok))
        # every successful commit is permanently consumed
        self.assertLessEqual(inv.available("a"), 20 - len(ok))

    def test_audit_failure_under_contention_leaks_nothing(self):
        def audit(rec):
            if int(rec["order_id"][1:]) % 2 == 0:
                raise ValueError("odd")
        inv = Inventory(audit=audit)
        inv.add_stock("a", 100)
        res = {}

        def f(i):
            try:
                res[i] = inv.reserve("o%d" % i, {"a": 1}, 60)
            except ValueError:
                res[i] = None
        self._run(f, 40)
        self.assertEqual(sum(1 for v in res.values() if v), 20)
        self.assertEqual(inv.available("a"), 80)


if __name__ == "__main__":
    unittest.main()
