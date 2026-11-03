import threading
import unittest

from inventory import Inventory


class Clk:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def mk(stock=None, audit=None):
    c = Clk()
    inv = Inventory(clock=c, audit=audit)
    for s, q in ({"a": 5, "b": 3} if stock is None else stock).items():
        inv.add_stock(s, q)
    return inv, c


class Base(unittest.TestCase):
    def snap(self, inv):
        return (dict(inv._stock), dict(inv._cq), dict(inv._reservations), dict(inv._committed))


class TestValidation(Base):
    def test_add_stock(self):
        inv, _ = mk({})
        for sku, q in [("", 1), (1, 1), ("a", 0), ("a", -1), ("a", True), ("a", 1.0), ("a", None)]:
            with self.assertRaises(ValueError):
                inv.add_stock(sku, q)
        self.assertEqual(inv.available("a"), 0)
        inv.add_stock("a", 2)
        inv.add_stock("a", 3)
        self.assertEqual(inv.available("a"), 5)

    def test_available_never_raises(self):
        inv, _ = mk()
        for x in (None, 1, [], ("a",), b"a", ""):
            self.assertEqual(inv.available(x), 0)
        self.assertEqual(inv.available("zzz"), 0)

    def test_reserve_bad_args(self):
        inv, _ = mk()
        s = self.snap(inv)
        nan, inf = float("nan"), float("inf")
        bad = [("", {"a": 1}, 1), (1, {"a": 1}, 1), (None, {"a": 1}, 1), ("o", {}, 1), ("o", None, 1),
               ("o", [("a", 1)], 1), ("o", {"": 1}, 1), ("o", {1: 1}, 1), ("o", {"a": 0}, 1),
               ("o", {"a": True}, 1), ("o", {"a": 1.0}, 1), ("o", {"a": -2}, 1),
               ("o", {"a": 1}, 0), ("o", {"a": 1}, -1), ("o", {"a": 1}, True), ("o", {"a": 1}, nan),
               ("o", {"a": 1}, inf), ("o", {"a": 1}, "5"), ("o", {"a": 1}, None),
               ("o", {"a": 1, "b": 0}, 1), ("o", {"a": 1}, 10 ** 400)]
        for a in bad:
            with self.assertRaises(ValueError, msg=a):
                inv.reserve(*a)
        self.assertEqual(s, self.snap(inv))

    def test_audit_not_called_on_false_or_valueerror(self):
        calls = []
        inv, _ = mk(audit=calls.append)
        self.assertFalse(inv.reserve("o", {"a": 99}, 5))
        with self.assertRaises(ValueError):
            inv.reserve("o", {"a": 0}, 5)
        self.assertEqual(calls, [])


class TestSemantics(Base):
    def test_reserve_and_all_or_nothing(self):
        inv, _ = mk()
        self.assertTrue(inv.reserve("o1", {"a": 2, "b": 1}, 10))
        self.assertEqual((inv.available("a"), inv.available("b")), (3, 2))
        s = self.snap(inv)
        self.assertFalse(inv.reserve("o2", {"a": 1, "b": 3}, 10))  # b short
        self.assertEqual(s, self.snap(inv))
        self.assertEqual((inv.available("a"), inv.available("b")), (3, 2))

    def test_ambiguity_unknown_sku_and_exact_boundary(self):
        inv, _ = mk()
        s = self.snap(inv)
        self.assertFalse(inv.reserve("o", {"a": 1, "nope": 1}, 5))  # never-added sku is short
        self.assertEqual(s, self.snap(inv))
        self.assertTrue(inv.reserve("o", {"a": 5, "b": 3}, 5))  # qty == available is not short
        self.assertEqual((inv.available("a"), inv.available("b")), (0, 0))
        self.assertFalse(inv.reserve("p", {"a": 1}, 5))  # one over
        inv2, _ = mk()
        self.assertFalse(inv2.reserve("o", {"a": 6}, 5))  # exactly one more than available

    def test_idempotent_retry(self):
        inv, _ = mk()
        self.assertTrue(inv.reserve("o", {"a": 2, "b": 1}, 10))
        self.assertTrue(inv.reserve("o", {"b": 1, "a": 2}, 10))  # order of keys irrelevant
        self.assertEqual(inv.available("a"), 3)
        s = self.snap(inv)
        for items in ({"a": 1, "b": 1}, {"a": 2}, {"a": 2, "b": 1, "c": 1}):
            with self.assertRaises(ValueError):
                inv.reserve("o", items, 10)
        self.assertEqual(s, self.snap(inv))

    def test_retry_does_not_extend_ttl(self):
        inv, c = mk()
        inv.reserve("o", {"a": 1}, 10)
        c.t = 105
        self.assertTrue(inv.reserve("o", {"a": 1}, 100))
        c.t = 110
        self.assertFalse(inv.commit("o"))  # still original expiry (fail closed)

    def test_committed_retry_and_different_items(self):
        inv, _ = mk()
        inv.reserve("o", {"a": 2}, 10)
        self.assertTrue(inv.commit("o"))
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))
        self.assertEqual(inv.available("a"), 3)
        s = self.snap(inv)
        with self.assertRaises(ValueError):
            inv.reserve("o", {"a": 1}, 10)
        self.assertEqual(s, self.snap(inv))

    def test_commit(self):
        inv, c = mk()
        inv.reserve("o", {"a": 2}, 10)
        self.assertTrue(inv.commit("o"))
        self.assertTrue(inv.commit("o"))
        self.assertEqual(inv.available("a"), 3)
        c.t = 10 ** 6  # committed never expires
        self.assertEqual(inv.available("a"), 3)
        self.assertTrue(inv.commit("o"))
        self.assertFalse(inv.release("o"))
        self.assertEqual(inv.available("a"), 3)
        self.assertFalse(inv.commit("unknown"))
        for x in (None, 1, b"o", ["o"], {"o"}, ("o",)):
            self.assertFalse(inv.commit(x))
            self.assertFalse(inv.release(x))
        self.assertFalse(inv.commit(""))

    def test_release_and_rereserve(self):
        inv, _ = mk()
        inv.reserve("o", {"a": 5}, 10)
        self.assertTrue(inv.release("o"))
        self.assertFalse(inv.release("o"))
        self.assertFalse(inv.commit("o"))
        self.assertEqual(inv.available("a"), 5)
        self.assertTrue(inv.reserve("o", {"a": 1}, 10))  # new reservation, different items ok
        self.assertEqual(inv.available("a"), 4)

    def test_expiry_exclusive_boundary(self):
        inv, c = mk()
        inv.reserve("o", {"a": 5}, 10)  # t=100, expires at 110
        c.t = 109.999
        self.assertEqual(inv.available("a"), 0)
        c.t = 110
        self.assertEqual(inv.available("a"), 5)
        self.assertFalse(inv.commit("o"))
        self.assertFalse(inv.release("o"))
        self.assertTrue(inv.reserve("o", {"a": 2}, 10))  # reusable after expiry
        self.assertEqual(inv.available("a"), 3)

    def test_expiry_commit_last_instant(self):
        inv, c = mk()
        inv.reserve("o", {"a": 1}, 10)
        c.t = 109.999
        self.assertTrue(inv.commit("o"))
        c.t = 200
        self.assertEqual(inv.available("a"), 4)

    def test_expired_release_false_and_available_pure(self):
        inv, c = mk()
        inv.reserve("o", {"a": 1}, 10)
        c.t = 110
        self.assertFalse(inv.release("o"))
        s = self.snap(inv)
        inv.available("a"), inv.available("zz")
        self.assertEqual(s, self.snap(inv))

    def test_expired_stock_reservable_by_other(self):
        inv, c = mk()
        inv.reserve("o", {"a": 5}, 10)
        c.t = 110
        self.assertTrue(inv.reserve("p", {"a": 5}, 10))
        self.assertFalse(inv.commit("o"))
        self.assertTrue(inv.commit("p"))

    def test_caller_mutation_isolated(self):
        inv, _ = mk()
        items = {"a": 1}
        inv.reserve("o", items, 10)
        items["a"] = 5
        items["b"] = 1
        self.assertEqual(inv.available("a"), 4)
        self.assertEqual(inv.available("b"), 3)

    def test_ttl_types(self):
        inv, _ = mk()
        self.assertTrue(inv.reserve("o", {"a": 1}, 1))
        self.assertTrue(inv.reserve("p", {"a": 1}, 0.5))
        from fractions import Fraction
        self.assertTrue(inv.reserve("q", {"a": 1}, Fraction(1, 2)))


class TestAuditAtomicity(Base):
    def test_audit_called_per_line_in_order_while_held(self):
        seen = []
        box = {}

        def audit(d):
            seen.append((d, box["inv"].available(d["sku"])))

        inv, _ = mk({"z": 4, "a": 5}, audit=audit)
        box["inv"] = inv
        self.assertTrue(inv.reserve("o", {"z": 2, "a": 3}, 10))
        self.assertEqual([d for d, _ in seen],
                         [{"order_id": "o", "sku": "z", "qty": 2}, {"order_id": "o", "sku": "a", "qty": 3}])
        self.assertEqual([av for _, av in seen], [2, 2])  # already held when audited

    def test_audit_raises_at_each_failure_point(self):
        for fail_at in range(3):
            n = []

            def audit(d, fail_at=fail_at):
                if len(n) == fail_at:
                    raise RuntimeError("boom")
                n.append(d)

            inv, _ = mk({"a": 5, "b": 5, "c": 5}, audit=audit)
            before = self.snap(inv)
            with self.assertRaises(RuntimeError) as cm:
                inv.reserve("o", {"a": 1, "b": 1, "c": 1}, 10)
            self.assertEqual(str(cm.exception), "boom")
            self.assertEqual(before, self.snap(inv))
            self.assertEqual([inv.available(s) for s in "abc"], [5, 5, 5])
            n[:] = [0, 0, 0]  # stop failing: len(n)==3 never equals fail_at<3
            self.assertTrue(inv.reserve("o", {"a": 1, "b": 1, "c": 1}, 10))  # same id usable again
            self.assertEqual([inv.available(s) for s in "abc"], [4, 4, 4])

    def test_audit_raises_keeps_earlier_reservation_exactly(self):
        mode = {"fail": False}

        def audit(d):
            if mode["fail"]:
                raise KeyError("x")

        inv, c = mk(audit=audit)
        inv.reserve("o", {"a": 2}, 10)
        before = self.snap(inv)
        mode["fail"] = True
        with self.assertRaises(KeyError):
            inv.reserve("o", {"a": 2}, 50)  # retry path: audit raises
        self.assertEqual(before, self.snap(inv))
        mode["fail"] = False
        c.t = 110
        self.assertFalse(inv.commit("o"))  # original expiry untouched

    def test_audit_raises_after_expired_earlier(self):
        mode = {"fail": False}
        inv, c = mk(audit=lambda d: (_ for _ in ()).throw(OSError("n")) if mode["fail"] else None)
        inv.reserve("o", {"a": 2}, 10)
        c.t = 120
        mode["fail"] = True
        with self.assertRaises(OSError):
            inv.reserve("o", {"a": 3}, 10)
        self.assertEqual(inv.available("a"), 5)
        self.assertFalse(inv.commit("o"))
        mode["fail"] = False
        self.assertTrue(inv.reserve("o", {"a": 3}, 10))

    def test_audit_baseexception_propagates_and_rolls_back(self):
        def audit(d):
            raise KeyboardInterrupt

        inv, _ = mk(audit=audit)
        with self.assertRaises(KeyboardInterrupt):
            inv.reserve("o", {"a": 1}, 10)
        self.assertEqual(inv.available("a"), 5)

    def test_audit_reentrant_no_deadlock(self):
        box = {}
        inv, _ = mk(audit=lambda d: box["inv"].available("a"))
        box["inv"] = inv
        self.assertTrue(inv.reserve("o", {"a": 1}, 5))


class _Boom(dict):
    """Test-only failure injection: dict op that raises (private state, not public API)."""
    def __init__(self, base, op):
        super().__init__(base)
        self.op = op

    def __setitem__(self, k, v):
        if self.op == "set":
            raise RuntimeError("inj")
        super().__setitem__(k, v)

    def __delitem__(self, k):
        if self.op == "del":
            raise RuntimeError("inj")
        super().__delitem__(k)

    def update(self, *a, **k):
        if self.op == "update":
            raise RuntimeError("inj")
        super().update(*a, **k)


class TestCommitFailureInjection(Base):
    def run_inj(self, attr, op):
        inv, c = mk()
        inv.reserve("o", {"a": 2, "b": 1}, 10)
        before = self.snap(inv)
        setattr(inv, attr, _Boom(getattr(inv, attr), op))
        with self.assertRaises(RuntimeError):
            inv.commit("o")
        setattr(inv, attr, dict(getattr(inv, attr)))
        self.assertEqual(before, self.snap(inv))  # no partial state
        self.assertEqual((inv.available("a"), inv.available("b")), (3, 2))
        self.assertTrue(inv.commit("o"))  # still committable afterwards
        self.assertEqual((inv.available("a"), inv.available("b")), (3, 2))

    def test_fail_at_committed_write(self):
        self.run_inj("_committed", "set")

    def test_fail_at_reservation_delete(self):
        self.run_inj("_reservations", "del")

    def test_fail_at_counter_update(self):
        self.run_inj("_cq", "update")

    def test_fail_at_reserve_insert(self):
        inv, _ = mk()
        before = self.snap(inv)
        inv._reservations = _Boom(inv._reservations, "set")
        with self.assertRaises(RuntimeError):
            inv.reserve("o", {"a": 1, "b": 1}, 10)
        inv._reservations = dict(inv._reservations)
        self.assertEqual(before, self.snap(inv))


class TestConcurrency(Base):
    def go(self, n, fn):
        bar = threading.Barrier(n)
        out = [None] * n
        errs = []

        def w(i):
            try:
                bar.wait()
                out[i] = fn(i)
            except BaseException as e:  # noqa
                errs.append(e)

        ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        return out

    def test_no_oversell_single_sku(self):
        inv, _ = mk({"a": 50})
        res = self.go(200, lambda i: inv.reserve(f"o{i}", {"a": 1}, 1000))
        self.assertEqual(sum(res), 50)
        self.assertEqual(inv.available("a"), 0)

    def test_all_or_nothing_under_contention(self):
        inv, _ = mk({"a": 10, "b": 10})
        def f(i):
            items = {"a": 1, "b": 1} if i % 2 else {"b": 1, "a": 1}
            return inv.reserve(f"o{i}", items, 1000)
        res = self.go(100, f)
        self.assertEqual(sum(res), 10)
        self.assertEqual((inv.available("a"), inv.available("b")), (0, 0))

    def test_commit_release_mix_conserves(self):
        inv, _ = mk({"a": 40})
        def f(i):
            ok = inv.reserve(f"o{i}", {"a": 2}, 1000)
            if not ok:
                return ("no", False)
            return ("c", inv.commit(f"o{i}")) if i % 2 else ("r", inv.release(f"o{i}"))
        res = self.go(100, f)
        committed = sum(1 for k, v in res if k == "c" and v)
        released = sum(1 for k, v in res if k == "r" and v)
        self.assertEqual(inv.available("a"), 40 - 2 * committed)
        self.assertLessEqual(committed * 2, 40)
        self.assertEqual(released + committed, sum(1 for k, _ in res if k != "no"))

    def test_concurrent_identical_retry_holds_once(self):
        inv, _ = mk({"a": 10})
        res = self.go(50, lambda i: inv.reserve("same", {"a": 3}, 1000))
        self.assertTrue(all(res))
        self.assertEqual(inv.available("a"), 7)

    def test_concurrent_commit_once(self):
        inv, _ = mk({"a": 10})
        inv.reserve("o", {"a": 3}, 1000)
        res = self.go(50, lambda i: inv.commit("o"))
        self.assertTrue(all(res))
        self.assertEqual(inv.available("a"), 7)

    def test_concurrent_add_stock(self):
        inv, _ = mk({})
        self.go(100, lambda i: inv.add_stock("a", 2))
        self.assertEqual(inv.available("a"), 200)

    def test_concurrent_audit_failures_leave_nothing(self):
        def audit(d):
            if int(d["order_id"][1:]) % 3 == 0:
                raise RuntimeError("x")
        inv, _ = mk({"a": 100}, audit=audit)
        def f(i):
            try:
                return inv.reserve(f"o{i}", {"a": 1}, 1000)
            except RuntimeError:
                return "err"
        res = self.go(90, f)
        self.assertEqual(res.count("err"), 30)
        self.assertEqual(inv.available("a"), 100 - res.count(True))
        self.assertEqual(res.count(True), 60)

    def test_expiry_races(self):
        inv, c = mk({"a": 20})
        for i in range(20):
            inv.reserve(f"o{i}", {"a": 1}, 10)
        c.t = 110
        res = self.go(40, lambda i: inv.reserve(f"n{i}", {"a": 1}, 10))
        self.assertEqual(sum(res), 20)
        self.assertEqual(inv.available("a"), 0)


if __name__ == "__main__":
    unittest.main()
