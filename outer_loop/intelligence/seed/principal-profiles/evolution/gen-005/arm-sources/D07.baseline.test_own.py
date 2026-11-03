import threading
import unittest

from exports import Exports


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def make(ttl=10, **kw):
    c = Clock()
    calls = []
    x = Exports(clock=c, notify=kw.pop("notify", calls.append), ttl=ttl, **kw)
    return x, c, calls


class Ctor(unittest.TestCase):
    def test_bad_ttl(self):
        for bad in (0, -1, True, False, float("nan"), "5", None, 0.0):
            with self.assertRaises(ValueError, msg=repr(bad)):
                Exports(ttl=bad)

    def test_good_ttl(self):
        Exports(ttl=0.001)
        Exports(ttl=float("inf"))

    def test_bad_notify(self):
        with self.assertRaises(ValueError):
            Exports(notify=5)


class Request(unittest.TestCase):
    def test_validation_no_change(self):
        x, _, calls = make()
        for k, d in (("", "d"), ("k", ""), (1, "d"), ("k", None), (None, None)):
            with self.assertRaises(ValueError):
                x.request(k, d)
        self.assertIsNone(x.state("k"))
        self.assertEqual(calls, [])

    def test_new_idempotent_conflict(self):
        x, _, calls = make()
        self.assertTrue(x.request("k", "d"))
        self.assertEqual(x.state("k"), "requested")
        self.assertTrue(x.request("k", "d"))
        with self.assertRaises(ValueError):
            x.request("k", "other")
        self.assertEqual(len(calls), 1)
        x.complete("k", [1])
        self.assertTrue(x.request("k", "d"))  # ready + same dataset
        with self.assertRaises(ValueError):
            x.request("k", "other")
        self.assertEqual(x.state("k"), "ready")
        self.assertEqual([c["kind"] for c in calls], ["requested", "ready"])

    def test_requested_never_expires(self):
        x, c, _ = make()
        x.request("k", "d")
        c.t += 10**9
        self.assertEqual(x.state("k"), "requested")
        self.assertTrue(x.complete("k", [1]))


class Complete(unittest.TestCase):
    def test_rows_validation(self):
        x, _, calls = make()
        x.request("k", "d")
        for bad in (None, (1,), "ab", {}):
            with self.assertRaises(ValueError):
                x.complete("k", bad)
        with self.assertRaises(ValueError):  # rows checked before key
            x.complete("unknown", None)
        self.assertEqual(x.state("k"), "requested")
        self.assertEqual(len(calls), 1)

    def test_unknown_before_request_nonstr(self):
        x, _, calls = make()
        self.assertFalse(x.complete("k", []))
        self.assertFalse(x.complete(5, []))
        self.assertFalse(x.complete(["k"], []))
        self.assertIsNone(x.state("k"))
        self.assertEqual(calls, [])

    def test_equal_rows_different_object_no_extension(self):
        x, c, calls = make(ttl=10)
        x.request("k", "d")
        x.complete("k", [[1], {"a": 2}])
        c.t += 9
        self.assertTrue(x.complete("k", [[1], {"a": 2}]))
        self.assertEqual(len(calls), 2)  # requested, ready only
        c.t += 1  # t0+10: not extended -> expired
        self.assertIsNone(x.state("k"))

    def test_different_rows_conflict(self):
        x, _, calls = make()
        x.request("k", "d")
        x.complete("k", [1])
        with self.assertRaises(ValueError):
            x.complete("k", [2])
        self.assertEqual(x.fetch("k"), [1])
        self.assertEqual(len(calls), 3)  # requested, ready, downloaded by the fetch above

    def test_stored_copy(self):
        x, _, _ = make()
        x.request("k", "d")
        rows = [[1, 2]]
        x.complete("k", rows)
        rows[0].append(3)
        rows.append(9)
        self.assertEqual(x.fetch("k"), [[1, 2]])

    def test_uncopyable_rows_leave_no_trace(self):
        x, _, calls = make()
        x.request("k", "d")
        with self.assertRaises(Exception):
            x.complete("k", [threading.Lock()])
        self.assertEqual(x.state("k"), "requested")
        self.assertEqual(len(calls), 1)
        self.assertTrue(x.complete("k", [1]))


class Fetch(unittest.TestCase):
    def test_none_cases(self):
        x, _, calls = make()
        self.assertIsNone(x.fetch("k"))
        self.assertIsNone(x.fetch(3))
        self.assertIsNone(x.fetch(["k"]))
        x.request("k", "d")
        self.assertIsNone(x.fetch("k"))  # still requested
        self.assertEqual(len(calls), 1)

    def test_copy_semantics(self):
        x, _, _ = make()
        x.request("k", "d")
        x.complete("k", [[1], 2])
        r = x.fetch("k")
        r[0].append(5)
        r.append(7)
        self.assertEqual(x.fetch("k"), [[1], 2])

    def test_empty_rows_ready(self):
        x, _, _ = make()
        x.request("k", "d")
        x.complete("k", [])
        self.assertEqual(x.fetch("k"), [])
        self.assertEqual(x.state("k"), "ready")

    def test_no_cross_key(self):
        x, _, _ = make()
        for k in "ab":
            x.request(k, "d")
            x.complete(k, [k])
        self.assertEqual(x.fetch("a"), ["a"])
        self.assertEqual(x.fetch("b"), ["b"])


class Expiry(unittest.TestCase):
    def test_boundary_exclusive(self):
        x, c, calls = make(ttl=10)
        x.request("k", "d")
        c.t = 105
        x.complete("k", [1])
        c.t = 114.999
        self.assertEqual(x.state("k"), "ready")
        self.assertEqual(x.fetch("k"), [1])
        c.t = 115
        self.assertIsNone(x.state("k"))
        self.assertIsNone(x.fetch("k"))
        self.assertFalse(x.complete("k", [1]))
        n = len(calls)
        self.assertFalse(x.complete("k", [1]))
        self.assertEqual(len(calls), n)

    def test_rerequest_after_expiry_any_dataset(self):
        x, c, calls = make(ttl=10)
        x.request("k", "d")
        x.complete("k", [1])
        x.fetch("k")
        c.t += 10
        self.assertTrue(x.request("k", "other"))
        self.assertEqual(x.state("k"), "requested")
        self.assertIsNone(x.fetch("k"))
        self.assertTrue(x.complete("k", [2]))
        self.assertEqual(x.fetch("k"), [2])
        # new export: fresh requested/ready/downloaded
        self.assertEqual([c_["kind"] for c_ in calls],
                         ["requested", "ready", "downloaded", "requested", "ready", "downloaded"])

    def test_complete_before_request_after_expiry(self):
        x, c, _ = make(ttl=10)
        x.request("k", "d")
        x.complete("k", [1])
        c.t += 10
        self.assertFalse(x.complete("k", [1]))
        self.assertIsNone(x.state("k"))


class Notify(unittest.TestCase):
    def test_payload_and_state_visible(self):
        seen = []
        x = None

        def n(ev):
            seen.append((ev, x.state(ev["key"])))
        x = Exports(clock=Clock(), notify=n, ttl=5)
        x.request("k", "d")
        x.complete("k", [1])
        x.fetch("k")
        x.fetch("k")
        self.assertEqual(seen, [({"kind": "requested", "key": "k"}, "requested"),
                                ({"kind": "ready", "key": "k"}, "ready"),
                                ({"kind": "downloaded", "key": "k"}, "ready")])

    def test_not_called_on_noop_paths(self):
        x, c, calls = make()
        x.complete("zz", [])
        x.fetch("zz")
        with self.assertRaises(ValueError):
            x.request("", "d")
        x.request("k", "d")
        x.request("k", "d")
        self.assertEqual(len(calls), 1)

    def _boom(self, fail_on):
        class Boom(Exception):
            pass
        state = {"fail": True}
        calls = []

        def n(ev):
            calls.append(ev["kind"])
            if ev["kind"] == fail_on and state["fail"]:
                raise Boom("x")
        return Boom, state, calls, n

    def test_request_rollback(self):
        Boom, st, calls, n = self._boom("requested")
        x = Exports(clock=Clock(), notify=n, ttl=5)
        with self.assertRaises(Boom):
            x.request("k", "d")
        self.assertIsNone(x.state("k"))
        self.assertFalse(x.complete("k", [1]))
        st["fail"] = False
        self.assertTrue(x.request("k", "other"))  # dataset not retained

    def test_complete_rollback(self):
        Boom, st, calls, n = self._boom("ready")
        x = Exports(clock=Clock(), notify=n, ttl=5)
        x.request("k", "d")
        with self.assertRaises(Boom):
            x.complete("k", [1])
        self.assertEqual(x.state("k"), "requested")
        self.assertIsNone(x.fetch("k"))
        st["fail"] = False
        self.assertTrue(x.complete("k", [2]))  # rows [1] not retained
        self.assertEqual(x.fetch("k"), [2])

    def test_complete_rollback_ttl_clock(self):
        Boom, st, calls, n = self._boom("ready")
        c = Clock()
        x = Exports(clock=c, notify=n, ttl=5)
        x.request("k", "d")
        with self.assertRaises(Boom):
            x.complete("k", [1])
        st["fail"] = False
        c.t += 100
        x.complete("k", [1])
        c.t += 4.9
        self.assertEqual(x.state("k"), "ready")  # ttl counted from the successful completion

    def test_fetch_rollback_not_first_download(self):
        Boom, st, calls, n = self._boom("downloaded")
        x = Exports(clock=Clock(), notify=n, ttl=5)
        x.request("k", "d")
        x.complete("k", [1])
        with self.assertRaises(Boom):
            x.fetch("k")
        self.assertEqual(x.state("k"), "ready")
        st["fail"] = False
        self.assertEqual(x.fetch("k"), [1])
        self.assertEqual(calls.count("downloaded"), 2)  # retried as first
        x.fetch("k")
        self.assertEqual(calls.count("downloaded"), 2)

    def test_exception_identity(self):
        err = RuntimeError("same")

        def n(ev):
            raise err
        x = Exports(clock=Clock(), notify=n)
        with self.assertRaises(RuntimeError) as cm:
            x.request("k", "d")
        self.assertIs(cm.exception, err)

    def test_reentrant_notify(self):
        x = None
        got = []

        def n(ev):
            got.append((x.state("k"), x.fetch("k")))
        x = Exports(clock=Clock(), notify=n)
        x.request("k", "d")
        x.complete("k", [1])  # notify re-enters via state/fetch; no deadlock
        self.assertEqual(got[1], ("ready", [1]))


class State(unittest.TestCase):
    def test_never_raises(self):
        x, _, _ = make()
        for k in (None, 1, ["k"], {}, b"k", object(), 1.5):
            self.assertIsNone(x.state(k))
            self.assertIsNone(x.fetch(k))
            self.assertFalse(x.complete(k, []))

    def test_read_only(self):
        x, _, calls = make()
        x.request("k", "d")
        x.state("k")
        x.state("k")
        self.assertEqual(len(calls), 1)
        self.assertIsNone(x.fetch("k"))


def run_threads(fn, n):
    barrier = threading.Barrier(n)
    out, errs = [None] * n, []

    def w(i):
        barrier.wait()
        try:
            out[i] = fn(i)
        except BaseException as e:  # noqa
            errs.append(e)
    ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
        assert not t.is_alive(), "deadlock"
    return out, errs


class Concurrency(unittest.TestCase):
    N = 32

    def test_request_same_key_one_notify(self):
        for _ in range(30):
            x, _, calls = make()
            out, errs = run_threads(lambda i: x.request("k", "d"), self.N)
            self.assertEqual(errs, [])
            self.assertTrue(all(out))
            self.assertEqual(len(calls), 1)

    def test_request_same_key_conflicting_datasets(self):
        for _ in range(30):
            x, _, calls = make()
            out, errs = run_threads(lambda i: x.request("k", "d%d" % (i % 2)), self.N)
            self.assertEqual(len(calls), 1)
            self.assertEqual(sum(1 for o in out if o is True), self.N // 2)
            self.assertEqual(len(errs), self.N // 2)
            self.assertTrue(all(isinstance(e, ValueError) for e in errs))

    def test_complete_race_one_ready(self):
        for _ in range(30):
            x, _, calls = make()
            x.request("k", "d")
            out, errs = run_threads(lambda i: x.complete("k", [1, 2]), self.N)
            self.assertEqual(errs, [])
            self.assertTrue(all(out))
            self.assertEqual([c["kind"] for c in calls].count("ready"), 1)

    def test_complete_race_different_rows_one_winner(self):
        for _ in range(30):
            x, _, calls = make()
            x.request("k", "d")
            out, errs = run_threads(lambda i: x.complete("k", [i % 2]), self.N)
            self.assertEqual([c["kind"] for c in calls].count("ready"), 1)
            self.assertEqual(len(errs), self.N // 2)
            self.assertIn(x.fetch("k"), ([0], [1]))

    def test_fetch_race_one_download(self):
        for _ in range(30):
            x, _, calls = make()
            x.request("k", "d")
            x.complete("k", [[1], [2]])
            out, errs = run_threads(lambda i: x.fetch("k"), self.N)
            self.assertEqual(errs, [])
            self.assertTrue(all(o == [[1], [2]] for o in out))
            self.assertEqual([c["kind"] for c in calls].count("downloaded"), 1)

    def test_fetch_race_failing_notify_exactly_one_success(self):
        for _ in range(30):
            lock, seen = threading.Lock(), []

            def n(ev):
                if ev["kind"] != "downloaded":
                    return
                with lock:
                    if not seen:
                        seen.append("fail")
                        raise KeyError("first")
                    seen.append("ok")
            x = Exports(clock=Clock(), notify=n)
            x.request("k", "d")
            x.complete("k", [1])
            out, errs = run_threads(lambda i: x.fetch("k"), self.N)
            self.assertEqual(len(errs), 1)
            self.assertEqual(seen.count("ok"), 1)  # first failed, next one counted as first
            self.assertEqual(sum(1 for o in out if o == [1]), self.N - 1)

    def test_distinct_keys_no_cross_serving(self):
        x, _, calls = make(ttl=1000)
        keys = ["k%d" % i for i in range(self.N)]

        def job(i):
            k = keys[i]
            x.request(k, "ds" + k)
            assert x.complete(k, [k] * 3)
            return [x.fetch(k) for _ in range(20)]
        out, errs = run_threads(job, self.N)
        self.assertEqual(errs, [])
        for i, o in enumerate(out):
            self.assertTrue(all(r == [keys[i]] * 3 for r in o))
        self.assertEqual(len(calls), 3 * self.N)

    def test_expiry_while_reading(self):
        # clock advances in the middle of concurrent fetches: each result is rows or None, never anything else
        x, c, _ = make(ttl=10)
        x.request("k", "d")
        x.complete("k", [7])
        stop = threading.Event()

        def adv():
            for _ in range(50):
                c.t += 0.5
            stop.set()
        t = threading.Thread(target=adv)

        def job(i):
            res = []
            while not stop.is_set():
                res.append(x.fetch("k"))
            res.append(x.fetch("k"))
            return res
        t.start()
        out, errs = run_threads(job, 8)
        t.join()
        self.assertEqual(errs, [])
        for res in out:
            self.assertTrue(all(r in ([7], None) for r in res))
            seen_none = False
            for r in res:  # monotone clock: once expired never valid again
                if r is None:
                    seen_none = True
                else:
                    self.assertFalse(seen_none)
        self.assertIsNone(x.fetch("k"))

    def test_mixed_stress_invariants(self):
        # random ops on few keys with TTL expiry; invariants: fetched rows always equal the rows completed for that key
        import random
        c = Clock(0)
        calls, lk = [], threading.Lock()

        def n(ev):
            with lk:
                calls.append(ev)
        x = Exports(clock=c, notify=n, ttl=3)

        def job(i):
            r = random.Random(i)
            for _ in range(400):
                k = "k%d" % r.randrange(4)
                op = r.randrange(5)
                try:
                    if op == 0:
                        x.request(k, "ds-" + k)
                    elif op == 1:
                        x.complete(k, [k, "rows"])
                    elif op == 2:
                        rows = x.fetch(k)
                        assert rows is None or rows == [k, "rows"], rows
                    elif op == 3:
                        assert x.state(k) in (None, "requested", "ready")
                    else:
                        c.t += 0.01
                except ValueError:
                    raise AssertionError("unexpected ValueError")
        out, errs = run_threads(job, 16)
        self.assertEqual(errs, [])
        # per key: downloaded never exceeds ready, ready never exceeds requested
        for k in ("k0", "k1", "k2", "k3"):
            kinds = [e["kind"] for e in calls if e["key"] == k]
            cnt = {m: kinds.count(m) for m in ("requested", "ready", "downloaded")}
            self.assertLessEqual(cnt["downloaded"], cnt["ready"])
            self.assertLessEqual(cnt["ready"], cnt["requested"])


if __name__ == "__main__":
    unittest.main()
