import random
import threading
import unittest

from inventory import Inventory


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def mk(stock=None, audit=None):
    c = Clock()
    inv = Inventory(c, audit=audit) if audit is not None else Inventory(c)
    for k, v in (stock or {}).items():
        inv.add_stock(k, v)
    return inv, c


class G_basic(unittest.TestCase):
    def test_stock_and_available(self):
        inv, c = mk({"a": 5})
        self.assertEqual(inv.available("a"), 5)
        self.assertEqual(inv.available("zz"), 0)
        inv.add_stock("a", 2)
        self.assertEqual(inv.available("a"), 7)

    def test_validation_changes_nothing(self):
        inv, c = mk({"a": 5})
        for sku, q in [("", 1), (None, 1), ("a", 0), ("a", -1), ("a", True), ("a", 1.0), (3, 1)]:
            with self.assertRaises(ValueError):
                inv.add_stock(sku, q)
        self.assertEqual(inv.available("a"), 5)

    def test_reserve_all_lines_or_nothing(self):
        inv, c = mk({"a": 5, "b": 1})
        self.assertIs(inv.reserve("o1", {"a": 2, "b": 2}, 10), False)
        self.assertEqual((inv.available("a"), inv.available("b")), (5, 1))
        self.assertIs(inv.reserve("o1", {"a": 2, "b": 1}, 10), True)
        self.assertEqual((inv.available("a"), inv.available("b")), (3, 0))

    def test_exact_fit_and_unknown_sku(self):
        inv, c = mk({"a": 5})
        self.assertIs(inv.reserve("o1", {"a": 5}, 1), True)
        self.assertIs(inv.reserve("o2", {"a": 1}, 1), False)
        self.assertIs(inv.reserve("o3", {"never": 1}, 1), False)
        self.assertEqual(inv.available("never"), 0)

    def test_commit_then_release_and_unknown(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 2}, 10)
        self.assertIs(inv.commit("o1"), True)
        self.assertEqual(inv.available("a"), 3)
        self.assertIs(inv.release("o1"), False)
        self.assertEqual(inv.available("a"), 3)
        self.assertIs(inv.commit("nope"), False)
        self.assertIs(inv.release("nope"), False)
        for bad in (None, 1, b"o1", ("o1",)):
            self.assertIs(inv.commit(bad), False)
            self.assertIs(inv.release(bad), False)

    def test_release_frees_and_blocks_commit(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 5}, 10)
        self.assertIs(inv.release("o1"), True)
        self.assertEqual(inv.available("a"), 5)
        self.assertIs(inv.release("o1"), False)
        self.assertIs(inv.commit("o1"), False)
        self.assertEqual(inv.available("a"), 5)


class G_idempotent_validation(unittest.TestCase):
    def test_same_items_is_noop_true(self):
        inv, c = mk({"a": 5})
        self.assertIs(inv.reserve("o1", {"a": 2}, 10), True)
        self.assertIs(inv.reserve("o1", {"a": 2}, 10), True)
        self.assertEqual(inv.available("a"), 3)

    def test_same_items_retry_does_not_extend_hold(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 2}, 10)
        c.t = 8
        self.assertIs(inv.reserve("o1", {"a": 2}, 10), True)
        c.t = 10
        self.assertEqual(inv.available("a"), 5)

    def test_different_items_raise_and_change_nothing(self):
        inv, c = mk({"a": 5, "b": 5})
        inv.reserve("o1", {"a": 2}, 10)
        for other in ({"a": 3}, {"a": 2, "b": 1}, {"b": 2}):
            with self.assertRaises(ValueError):
                inv.reserve("o1", other, 10)
        self.assertEqual((inv.available("a"), inv.available("b")), (3, 5))

    def test_committed_order_id_is_sticky(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 2}, 10)
        inv.commit("o1")
        c.t = 1000
        self.assertIs(inv.reserve("o1", {"a": 2}, 10), True)
        self.assertEqual(inv.available("a"), 3)
        with self.assertRaises(ValueError):
            inv.reserve("o1", {"a": 1}, 10)
        self.assertEqual(inv.available("a"), 3)
        self.assertIs(inv.commit("o1"), True)
        self.assertEqual(inv.available("a"), 3)

    def test_reuse_after_release_or_expiry_is_new(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 2}, 10)
        inv.release("o1")
        self.assertIs(inv.reserve("o1", {"a": 4}, 10), True)
        self.assertEqual(inv.available("a"), 1)
        c.t = 10
        self.assertIs(inv.reserve("o1", {"a": 1}, 10), True)
        self.assertEqual(inv.available("a"), 4)

    def test_validation_is_before_any_effect(self):
        calls = []
        inv, c = mk({"a": 5}, audit=calls.append)
        bad = [("", {"a": 1}, 1), (None, {"a": 1}, 1), ("o", {}, 1), ("o", None, 1), ("o", [("a", 1)], 1), ("o", {"a": 1, "b": 0}, 1),
               ("o", {"a": 1, "": 1}, 1), ("o", {"a": True}, 1), ("o", {"a": 1.0}, 1), ("o", {1: 1}, 1), ("o", {"a": 1}, 0), ("o", {"a": 1}, -3),
               ("o", {"a": 1}, True), ("o", {"a": 1}, None), ("o", {"a": 1}, float("nan")), ("o", {"a": 1}, "5")]
        for oid, items, ttl in bad:
            with self.assertRaises(ValueError, msg=repr((oid, items, ttl))):
                inv.reserve(oid, items, ttl)
        self.assertEqual(inv.available("a"), 5)
        self.assertEqual(calls, [])

    def test_valid_ttl_shapes(self):
        inv, c = mk({"a": 5})
        self.assertIs(inv.reserve("o1", {"a": 1}, 0.5), True)
        self.assertIs(inv.reserve("o2", {"a": 1}, 3), True)
        c.t = 0.5
        self.assertEqual(inv.available("a"), 4)


class G_failure_injection(unittest.TestCase):
    def _fail_at(self, k, items, prior=None):
        seen = []

        def audit(ev):
            seen.append(ev)
            if len(seen) == k:
                raise RuntimeError("boom")

        inv, c = mk({s: 10 for s in items} | {"x": 4}, audit=audit)
        return inv, c, seen

    def test_audit_called_once_per_line_in_order_with_payload(self):
        seen = []
        inv, c = mk({"a": 5, "b": 5, "c": 5}, audit=seen.append)
        self.assertIs(inv.reserve("o1", {"b": 2, "a": 1, "c": 3}, 10), True)
        self.assertEqual(seen, [{"order_id": "o1", "sku": "b", "qty": 2}, {"order_id": "o1", "sku": "a", "qty": 1}, {"order_id": "o1", "sku": "c", "qty": 3}])

    def test_audit_not_called_on_false_validation_or_idempotent_retry(self):
        seen = []
        inv, c = mk({"a": 1}, audit=seen.append)
        inv.reserve("o1", {"a": 5}, 10)
        with self.assertRaises(ValueError):
            inv.reserve("o2", {"a": 0}, 10)
        self.assertEqual(seen, [])
        inv.reserve("o3", {"a": 1}, 10)
        self.assertEqual(len(seen), 1)
        inv.reserve("o3", {"a": 1}, 10)
        self.assertEqual(len(seen), 1)

    def test_failure_at_every_line_leaves_no_trace(self):
        items = {"a": 1, "b": 2, "c": 3, "d": 1}
        for k in range(1, 5):
            inv, c, seen = self._fail_at(k, items)
            with self.assertRaises(RuntimeError):
                inv.reserve("o1", items, 10)
            for s in items:
                self.assertEqual(inv.available(s), 10, msg=(k, s))
            self.assertIs(inv.commit("o1"), False)
            self.assertIs(inv.release("o1"), False)
            self.assertIs(inv.reserve("o1", items, 10), True)
            self.assertEqual(inv.available("a"), 9)

    def test_exception_type_and_identity_propagate(self):
        err = KeyError("x")

        def audit(ev):
            raise err

        inv, c = mk({"a": 5}, audit=audit)
        with self.assertRaises(KeyError) as cm:
            inv.reserve("o1", {"a": 1}, 10)
        self.assertIs(cm.exception, err)

    def test_failure_does_not_disturb_expired_predecessor_or_others(self):
        boom = [False]

        def audit(ev):
            if boom[0] and ev["order_id"] == "o1":
                raise RuntimeError("boom")

        inv, c = mk({"a": 5}, audit=audit)
        inv.reserve("o1", {"a": 2}, 10)
        inv.reserve("o9", {"a": 1}, 10)
        c.t = 10  # o1 expired
        boom[0] = True
        with self.assertRaises(RuntimeError):
            inv.reserve("o1", {"a": 1}, 10)
        self.assertEqual(inv.available("a"), 5 - 0)  # both expired at t=10
        self.assertIs(inv.commit("o1"), False)

    def test_failure_on_retry_keeps_the_original_reservation_untouched(self):
        # same order_id, different items -> ValueError path; audit must not run and nothing changes
        seen = []
        inv, c = mk({"a": 5}, audit=seen.append)
        inv.reserve("o1", {"a": 2}, 10)
        n = len(seen)
        with self.assertRaises(ValueError):
            inv.reserve("o1", {"a": 3}, 10)
        self.assertEqual(len(seen), n)
        self.assertEqual(inv.available("a"), 3)
        self.assertIs(inv.commit("o1"), True)

    def test_failure_then_other_orders_see_full_stock(self):
        inv, c, seen = self._fail_at(2, {"a": 1, "b": 1})
        with self.assertRaises(RuntimeError):
            inv.reserve("o1", {"a": 10, "b": 10}, 10)
        self.assertIs(inv.reserve("o2", {"a": 10, "b": 10}, 10), True)

    def test_random_failure_injection_matches_model(self):
        rnd = random.Random(20261103)
        for _ in range(60):
            skus = ["a", "b", "c"]
            fail_on = [None]

            def audit(ev, fail_on=fail_on):
                fail_on[0] = (fail_on[0] or 0) - 1 if fail_on[0] else None
                if fail_on[0] == 0:
                    raise RuntimeError("x")

            inv, c = mk({s: rnd.randint(3, 8) for s in skus}, audit=audit)
            base = {s: inv.available(s) for s in skus}
            held = dict.fromkeys(skus, 0)
            for i in range(12):
                items = {s: rnd.randint(1, 3) for s in rnd.sample(skus, rnd.randint(1, 3))}
                fail_on[0] = rnd.choice([None, 1, 2, 3])
                fits = all(base[s] - held[s] >= q for s, q in items.items())
                try:
                    ok = inv.reserve(f"o{i}", items, 1000)
                except RuntimeError:
                    self.assertTrue(fits)
                    self.assertLessEqual(fail_on[0] is not None, True)
                    ok = None
                if ok:
                    for s, q in items.items():
                        held[s] += q
                self.assertEqual(ok is True, fits and ok is not None)
                for s in skus:
                    self.assertEqual(inv.available(s), base[s] - held[s])


class G_expiry_boundaries(unittest.TestCase):
    def test_exclusive_end(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 5}, 10)
        c.t = 9.999
        self.assertEqual(inv.available("a"), 0)
        self.assertIs(inv.commit("o1"), True)

    def test_expired_at_exact_instant(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 5}, 10)
        c.t = 10
        self.assertEqual(inv.available("a"), 5)
        self.assertIs(inv.commit("o1"), False)
        self.assertIs(inv.release("o1"), False)
        self.assertIs(inv.reserve("o2", {"a": 5}, 1), True)

    def test_commit_survives_expiry_time(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 3}, 10)
        inv.commit("o1")
        c.t = 10 ** 6
        self.assertEqual(inv.available("a"), 2)

    def test_reserve_time_is_taken_at_call(self):
        inv, c = mk({"a": 5})
        c.t = 100
        inv.reserve("o1", {"a": 1}, 5)
        c.t = 104.9
        self.assertEqual(inv.available("a"), 4)
        c.t = 105
        self.assertEqual(inv.available("a"), 5)

    def test_expiry_frees_only_the_expired_one(self):
        inv, c = mk({"a": 10})
        inv.reserve("o1", {"a": 3}, 5)
        inv.reserve("o2", {"a": 4}, 50)
        c.t = 5
        self.assertEqual(inv.available("a"), 6)
        self.assertIs(inv.reserve("o3", {"a": 6}, 5), True)
        self.assertIs(inv.reserve("o4", {"a": 1}, 5), False)

    def test_clock_called_through_injected_clock_only(self):
        inv, c = mk({"a": 1})
        c.t = 1e9
        self.assertIs(inv.reserve("o1", {"a": 1}, 1), True)


class G_commit_release_states(unittest.TestCase):
    def test_double_commit_is_true_and_consumes_once(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 2}, 10)
        self.assertIs(inv.commit("o1"), True)
        self.assertIs(inv.commit("o1"), True)
        self.assertEqual(inv.available("a"), 3)

    def test_commit_after_expiry_false_even_if_nobody_took_stock(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 2}, 10)
        c.t = 11
        self.assertIs(inv.commit("o1"), False)
        self.assertEqual(inv.available("a"), 5)

    def test_released_then_commit_false_then_reservable_again(self):
        inv, c = mk({"a": 5})
        inv.reserve("o1", {"a": 5}, 10)
        inv.release("o1")
        self.assertIs(inv.commit("o1"), False)
        self.assertIs(inv.reserve("o1", {"a": 5}, 10), True)
        self.assertIs(inv.commit("o1"), True)

    def test_commit_blocks_new_reservation_over_physical_stock(self):
        inv, c = mk({"a": 3})
        inv.reserve("o1", {"a": 3}, 10)
        inv.commit("o1")
        c.t = 10 ** 5
        self.assertIs(inv.reserve("o2", {"a": 1}, 10), False)
        inv.add_stock("a", 1)
        self.assertIs(inv.reserve("o2", {"a": 1}, 10), True)

    def test_methods_never_raise_on_odd_ids(self):
        inv, c = mk({"a": 1})
        for bad in (None, 0, "", object(), 3.5, [], {}):
            self.assertIs(inv.commit(bad), False)
            self.assertIs(inv.release(bad), False)
        self.assertEqual(inv.available("a"), 1)
        self.assertEqual(inv.available(None), 0)
        self.assertEqual(inv.available(5), 0)


class Model:
    def __init__(self):
        self.stock, self.r = {}, {}

    def now_live(self, r, t):
        return r["st"] == "c" or (r["st"] == "r" and t < r["exp"])

    def avail(self, s, t):
        return self.stock.get(s, 0) - sum(r["it"].get(s, 0) for r in self.r.values() if self.now_live(r, t))

    def reserve(self, o, it, ttl, t):
        r = self.r.get(o)
        if r and self.now_live(r, t):
            if r["it"] == it:
                return True
            raise ValueError
        if any(self.avail(s, t) < q for s, q in it.items()):
            return False
        self.r[o] = {"it": dict(it), "exp": t + ttl, "st": "r"}
        return True

    def commit(self, o, t):
        r = self.r.get(o)
        if not r:
            return False
        if r["st"] == "c":
            return True
        if r["st"] == "r" and t < r["exp"]:
            r["st"] = "c"
            return True
        return False

    def release(self, o, t):
        r = self.r.get(o)
        if r and r["st"] == "r" and t < r["exp"]:
            r["st"] = "x"
            return True
        return False


class G_model_random(unittest.TestCase):
    def test_random_sequences_match_reference_model(self):
        rnd = random.Random(20261104)
        for seq in range(400):
            inv, c = mk()
            m = Model()
            skus = ["a", "b", "c", "d"]
            for s in skus:
                q = rnd.randint(1, 9)
                inv.add_stock(s, q)
                m.stock[s] = q
            for step in range(45):
                op = rnd.choice(["res", "res", "res", "commit", "release", "tick", "tick", "add", "avail"])
                o = f"o{rnd.randint(0, 7)}"
                if op == "res":
                    it = {s: rnd.randint(1, 4) for s in rnd.sample(skus, rnd.randint(1, 3))}
                    ttl = rnd.choice([1, 2, 3, 5, 8])
                    try:
                        exp = m.reserve(o, it, ttl, c.t)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            inv.reserve(o, it, ttl)
                    else:
                        self.assertIs(inv.reserve(o, it, ttl), exp, msg=(seq, step, op))
                elif op == "commit":
                    self.assertIs(inv.commit(o), m.commit(o, c.t), msg=(seq, step, op))
                elif op == "release":
                    self.assertIs(inv.release(o), m.release(o, c.t), msg=(seq, step, op))
                elif op == "tick":
                    c.t += rnd.choice([0, 1, 1, 2, 3])
                elif op == "add":
                    s = rnd.choice(skus)
                    q = rnd.randint(1, 3)
                    inv.add_stock(s, q)
                    m.stock[s] += q
                for s in skus:
                    self.assertEqual(inv.available(s), m.avail(s, c.t), msg=(seq, step, op, s))
                    self.assertGreaterEqual(inv.available(s), 0)


class G_concurrency_v5(unittest.TestCase):
    def test_never_oversells_last_units(self):
        for _ in range(20):
            inv = Inventory(lambda: 0.0)
            inv.add_stock("a", 7)
            out = []
            barrier = threading.Barrier(24)

            def worker(i):
                barrier.wait()
                out.append(inv.reserve(f"o{i}", {"a": 1}, 100))

            ts = [threading.Thread(target=worker, args=(i,)) for i in range(24)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(sum(out), 7)
            self.assertEqual(inv.available("a"), 0)

    def test_multi_item_orders_stay_all_or_nothing_under_contention(self):
        inv = Inventory(lambda: 0.0)
        inv.add_stock("a", 5)
        inv.add_stock("b", 5)
        out = {}
        barrier = threading.Barrier(16)

        def worker(i):
            barrier.wait()
            out[i] = inv.reserve(f"o{i}", {"a": 1, "b": 1} if i % 2 else {"b": 1, "a": 1}, 100)

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(out.values()), 5)
        self.assertEqual((inv.available("a"), inv.available("b")), (0, 0))

    def test_same_order_id_concurrently_holds_once(self):
        inv = Inventory(lambda: 0.0)
        inv.add_stock("a", 10)
        res = []
        barrier = threading.Barrier(12)

        def worker():
            barrier.wait()
            res.append(inv.reserve("same", {"a": 4}, 100))

        ts = [threading.Thread(target=worker) for _ in range(12)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(res))
        self.assertEqual(inv.available("a"), 6)

    def test_commit_and_release_race_has_one_winner(self):
        for _ in range(30):
            inv = Inventory(lambda: 0.0)
            inv.add_stock("a", 3)
            inv.reserve("o", {"a": 3}, 100)
            r = {}
            barrier = threading.Barrier(2)

            def w(name, fn):
                barrier.wait()
                r[name] = fn("o")

            ts = [threading.Thread(target=w, args=("c", inv.commit)), threading.Thread(target=w, args=("r", inv.release))]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(inv.available("a"), 0 if r["c"] else 3)
            self.assertNotEqual(r["c"], r["r"])

    def test_failing_audit_under_contention_leaves_no_partial_hold(self):
        def audit(ev):
            if ev["order_id"].startswith("bad"):
                raise RuntimeError("x")

        inv = Inventory(lambda: 0.0, audit=audit)
        inv.add_stock("a", 6)
        inv.add_stock("b", 6)
        barrier = threading.Barrier(20)

        def worker(i):
            barrier.wait()
            try:
                inv.reserve(f"{'bad' if i % 2 else 'ok'}{i}", {"a": 1, "b": 1}, 100)
            except RuntimeError:
                pass

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(inv.available("a"), 0)  # 10 ok orders would take 10 > 6: exactly 6 succeed
        self.assertEqual(inv.available("a"), inv.available("b"))


if __name__ == "__main__":
    unittest.main()
