import math
import threading
import unittest

from exports import Exports


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def make(ttl=10, notify=True):
    clk, events = Clock(), []
    n = events.append if notify else None
    return Exports(clock=clk, notify=n, ttl=ttl), clk, events


def kinds(events):
    return [(e["kind"], e["key"]) for e in events]


class TestR1(unittest.TestCase):
    def test_bad_ttl(self):
        for bad in (0, -1, 0.0, True, False, float("nan"), "5", None, [1], -math.inf):
            with self.assertRaises(ValueError, msg=repr(bad)):
                Exports(ttl=bad)

    def test_good_ttl(self):
        for ok in (1, 0.5, 1e-9, math.inf):
            Exports(ttl=ok)
        Exports()


class TestRequest(unittest.TestCase):
    def test_validation_changes_nothing(self):
        e, _, ev = make()
        for k, d in (("", "d"), ("k", ""), (1, "d"), ("k", None), (None, None), (b"k", "d")):
            with self.assertRaises(ValueError):
                e.request(k, d)
        self.assertIsNone(e.state("k"))
        self.assertEqual(ev, [])

    def test_new_same_different(self):
        e, _, ev = make()
        self.assertIs(e.request("k", "d"), True)
        self.assertEqual(e.state("k"), "requested")
        self.assertIs(e.request("k", "d"), True)
        with self.assertRaises(ValueError):
            e.request("k", "other")
        self.assertEqual(e.state("k"), "requested")
        self.assertEqual(kinds(ev), [("requested", "k")])  # retry/ValueError: no notify

    def test_ready_same_and_different_dataset(self):
        e, _, ev = make()
        e.request("k", "d")
        e.complete("k", [1])
        self.assertIs(e.request("k", "d"), True)
        with self.assertRaises(ValueError):
            e.request("k", "x")
        self.assertEqual(e.fetch("k"), [1])
        self.assertEqual(kinds(ev), [("requested", "k"), ("ready", "k"), ("downloaded", "k")])


class TestComplete(unittest.TestCase):
    def test_unknown_nonstr_before_request(self):
        e, _, ev = make()
        self.assertIs(e.complete("nope", [1]), False)
        self.assertIs(e.complete(5, [1]), False)
        self.assertIs(e.complete([], [1]), False)  # unhashable key
        self.assertIsNone(e.state("nope"))
        self.assertIsNone(e.fetch("nope"))
        self.assertEqual(ev, [])

    def test_rows_must_be_list_first(self):
        e, _, ev = make()
        e.request("k", "d")
        for bad in (None, (1,), "ab", {1: 2}, 5):
            with self.assertRaises(ValueError):
                e.complete("k", bad)
            with self.assertRaises(ValueError):
                e.complete("unknown", bad)
            with self.assertRaises(ValueError):
                e.complete(5, bad)
        self.assertEqual(e.state("k"), "requested")
        self.assertEqual(kinds(ev), [("requested", "k")])

    def test_stores_copy(self):
        e, _, _ = make()
        e.request("k", "d")
        rows = [[1, 2], {"a": 1}]
        e.complete("k", rows)
        rows[0].append(3)
        rows.append("x")
        self.assertEqual(e.fetch("k"), [[1, 2], {"a": 1}])

    def test_empty_rows_ok(self):
        e, _, _ = make()
        e.request("k", "d")
        self.assertIs(e.complete("k", []), True)
        self.assertEqual(e.fetch("k"), [])
        self.assertEqual(e.state("k"), "ready")

    def test_equal_rows_is_noop_new_object_no_extension_no_notify(self):
        e, clk, ev = make(ttl=10)
        e.request("k", "d")
        e.complete("k", [{"a": 1}])
        clk.t = 105
        self.assertIs(e.complete("k", [{"a": 1}]), True)  # different list object, equal rows
        clk.t = 109.999
        self.assertEqual(e.fetch("k"), [{"a": 1}])
        clk.t = 110  # still 100 + 10: not extended by the retry at 105
        self.assertIsNone(e.fetch("k"))
        self.assertEqual(kinds(ev), [("requested", "k"), ("ready", "k"), ("downloaded", "k")])

    def test_different_rows_raise_unchanged(self):
        e, clk, ev = make()
        e.request("k", "d")
        e.complete("k", [1])
        clk.t = 105
        with self.assertRaises(ValueError):
            e.complete("k", [2])
        self.assertEqual(e.fetch("k"), [1])
        clk.t = 110
        self.assertIsNone(e.fetch("k"))  # not extended
        self.assertEqual(kinds(ev), [("requested", "k"), ("ready", "k"), ("downloaded", "k")])

    def test_validity_from_completion_not_request(self):
        e, clk, _ = make(ttl=10)
        e.request("k", "d")
        clk.t = 1000  # a requested export never expires
        self.assertEqual(e.state("k"), "requested")
        self.assertIs(e.complete("k", [1]), True)
        clk.t = 1009.5
        self.assertEqual(e.fetch("k"), [1])


class TestFetchState(unittest.TestCase):
    def test_none_cases(self):
        e, _, ev = make()
        e.request("k", "d")
        for k in ("k", "zz", 1, None, [], {}):
            self.assertIsNone(e.fetch(k))
        for k in ("zz", 1, None, [], {}):
            self.assertIsNone(e.state(k))
        self.assertEqual(kinds(ev), [("requested", "k")])  # fetch of requested: no downloaded

    def test_returned_list_is_copy(self):
        e, _, _ = make()
        e.request("k", "d")
        e.complete("k", [[1], [2]])
        a = e.fetch("k")
        a.append(9)
        a[0].append(9)
        self.assertEqual(e.fetch("k"), [[1], [2]])

    def test_state_does_not_change_state(self):
        e, clk, ev = make(ttl=10)
        e.request("k", "d")
        e.complete("k", [1])
        e.state("k")
        e.state("k")
        self.assertEqual(kinds(ev), [("requested", "k"), ("ready", "k")])  # state() is not a download
        e.fetch("k")
        self.assertEqual(kinds(ev)[-1], ("downloaded", "k"))


class TestExpiry(unittest.TestCase):
    def setUp(self):
        self.e, self.clk, self.ev = make(ttl=10)
        self.e.request("k", "d")
        self.e.complete("k", [1])  # completed at t=100

    def test_last_valid_instant(self):
        self.clk.t = 109.999999
        self.assertEqual(self.e.state("k"), "ready")
        self.assertEqual(self.e.fetch("k"), [1])

    def test_boundary_expired_everywhere(self):
        self.clk.t = 110
        self.assertIsNone(self.e.state("k"))
        self.assertIsNone(self.e.fetch("k"))
        self.assertIs(self.e.complete("k", [1]), False)
        self.assertIs(self.e.complete("k", [2]), False)  # no ValueError for expired
        self.assertEqual(kinds(self.ev), [("requested", "k"), ("ready", "k")])

    def test_rerequest_any_dataset_is_new_export(self):
        self.e.fetch("k")
        self.clk.t = 110
        self.assertIs(self.e.request("k", "other"), True)
        self.assertEqual(self.e.state("k"), "requested")
        self.assertIsNone(self.e.fetch("k"))  # old rows gone
        self.assertIs(self.e.complete("k", [7]), True)  # new validity from t=110
        self.clk.t = 119.5
        self.assertEqual(self.e.fetch("k"), [7])  # fresh "downloaded" for the new export
        self.assertEqual([k for k, _ in kinds(self.ev)],
                         ["requested", "ready", "downloaded", "requested", "ready", "downloaded"])
        self.clk.t = 120
        self.assertIsNone(self.e.fetch("k"))

    def test_rerequest_same_dataset_after_expiry_also_new(self):
        self.clk.t = 500
        self.assertIs(self.e.request("k", "d"), True)
        self.assertEqual(self.e.state("k"), "requested")
        self.assertIsNone(self.e.fetch("k"))

    def test_expiry_noticed_by_request_only_path(self):
        self.clk.t = 110
        # request is the first call after expiry: must not raise for a different dataset
        self.assertIs(self.e.request("k", "zzz"), True)

    def test_fetch_does_not_extend(self):
        self.clk.t = 109
        self.e.fetch("k")
        self.clk.t = 110
        self.assertIsNone(self.e.fetch("k"))

    def test_float_ttl(self):
        e, clk, _ = make(ttl=0.5)
        e.request("k", "d")
        clk.t = 100.0
        e.complete("k", [1])
        clk.t = 100.49
        self.assertEqual(e.fetch("k"), [1])
        clk.t = 100.5
        self.assertIsNone(e.fetch("k"))


class TestNotify(unittest.TestCase):
    def test_state_visible_inside_callable(self):
        seen = []
        holder = {}

        def n(ev):
            seen.append((ev["kind"], holder["e"].state(ev["key"])))
        e = Exports(clock=Clock(), notify=n, ttl=10)
        holder["e"] = e
        e.request("k", "d")
        e.complete("k", [1])
        e.fetch("k")
        e.fetch("k")
        self.assertEqual(seen, [("requested", "requested"), ("ready", "ready"), ("downloaded", "ready")])

    def test_dict_shape_and_fresh(self):
        e, _, ev = make()
        e.request("k", "d")
        self.assertEqual(ev[0], {"kind": "requested", "key": "k"})

    def test_retries_fire_once_per_state_change(self):
        # E3 boundary of both readings: count side effect across every retry / no-op
        e, _, ev = make()
        for _ in range(3):
            e.request("k", "d")
        for _ in range(3):
            e.complete("k", [1, 2])
        for _ in range(3):
            e.fetch("k")
        self.assertEqual(kinds(ev), [("requested", "k"), ("ready", "k"), ("downloaded", "k")])

    def test_no_notify_for_false_none_valueerror(self):
        e, _, ev = make()
        e.complete("x", [1])
        e.fetch("x")
        e.state("x")
        with self.assertRaises(ValueError):
            e.request("", "d")
        with self.assertRaises(ValueError):
            e.complete("x", None)
        e.request("k", "d")
        with self.assertRaises(ValueError):
            e.request("k", "other")
        e.fetch("k")
        self.assertEqual(kinds(ev), [("requested", "k")])

    def test_notify_none_ok(self):
        e, _, _ = make(notify=False)
        e.request("k", "d")
        e.complete("k", [1])
        self.assertEqual(e.fetch("k"), [1])


class Boom(Exception):
    pass


class FailOnce:
    """notify that raises the same exception object for chosen kinds while armed."""
    def __init__(self, kind):
        self.kind, self.armed, self.err, self.calls = kind, True, Boom("x"), []

    def __call__(self, ev):
        self.calls.append(dict(ev))
        if self.armed and ev["kind"] == self.kind:
            raise self.err


class TestRollback(unittest.TestCase):
    def mk(self, kind, ttl=10):
        n = FailOnce(kind)
        clk = Clock()
        return Exports(clock=clk, notify=n, ttl=ttl), clk, n

    def test_request_failure_leaves_no_trace(self):
        e, _, n = self.mk("requested")
        with self.assertRaises(Boom) as cm:
            e.request("k", "d")
        self.assertIs(cm.exception, n.err)
        self.assertIsNone(e.state("k"))
        self.assertIsNone(e.fetch("k"))
        self.assertIs(e.complete("k", [1]), False)
        # dataset binding must not survive
        n.armed = False
        self.assertIs(e.request("k", "other"), True)
        self.assertEqual(e.state("k"), "requested")

    def test_request_failure_after_expiry(self):
        n = FailOnce("requested")
        n.armed = False
        clk = Clock()
        e = Exports(clock=clk, notify=n, ttl=10)
        e.request("k", "d")
        e.complete("k", [1])
        clk.t = 110
        n.armed = True
        with self.assertRaises(Boom):
            e.request("k", "d2")
        self.assertIsNone(e.state("k"))
        n.armed = False
        self.assertIs(e.request("k", "d3"), True)

    def test_complete_failure_leaves_requested(self):
        e, clk, n = self.mk("ready")
        e.request("k", "d")
        with self.assertRaises(Boom) as cm:
            e.complete("k", [1])
        self.assertIs(cm.exception, n.err)
        self.assertEqual(e.state("k"), "requested")
        self.assertIsNone(e.fetch("k"))
        self.assertIs(e.request("k", "d"), True)
        with self.assertRaises(ValueError):
            e.request("k", "other")  # dataset binding intact
        n.armed = False
        clk.t = 150
        self.assertIs(e.complete("k", [2]), True)  # fresh validity from retry time, not first attempt
        clk.t = 159.9
        self.assertEqual(e.fetch("k"), [2])
        clk.t = 160
        self.assertIsNone(e.fetch("k"))
        self.assertEqual([c["kind"] for c in n.calls],
                         ["requested", "ready", "ready", "downloaded"])

    def test_fetch_failure_not_a_download(self):
        e, clk, n = self.mk("downloaded")
        e.request("k", "d")
        e.complete("k", [1])
        with self.assertRaises(Boom) as cm:
            e.fetch("k")
        self.assertIs(cm.exception, n.err)
        self.assertEqual(e.state("k"), "ready")
        n.armed = False
        self.assertEqual(e.fetch("k"), [1])  # first successful fetch notifies again
        e.fetch("k")
        self.assertEqual([c["kind"] for c in n.calls],
                         ["requested", "ready", "downloaded", "downloaded"])

    def test_snapshot_equality_around_failure(self):
        for kind, prep in (("requested", lambda e: None),
                           ("ready", lambda e: e.request("k", "d")),
                           ("downloaded", lambda e: (e.request("k", "d"), e.complete("k", [1])))):
            n = FailOnce(kind)
            n.armed = False
            e = Exports(clock=Clock(), notify=n, ttl=10)
            prep(e)
            n.armed = True
            before = repr(e._d)
            call = {"requested": lambda: e.request("k", "d"),
                    "ready": lambda: e.complete("k", [1]),
                    "downloaded": lambda: e.fetch("k")}[kind]
            with self.assertRaises(Boom):
                call()
            self.assertEqual(repr(e._d), before, kind)

    def test_clock_error_leaves_no_trace(self):
        calls = {"n": 0}

        def bad():
            calls["n"] += 1
            raise RuntimeError("clock")
        e = Exports(clock=bad, ttl=10)
        with self.assertRaises(RuntimeError):
            e.request("k", "d")
        self.assertIsNone(e.state("k"))  # state never raises

    def test_deepcopy_failure_before_change(self):
        e, _, ev = make()
        e.request("k", "d")

        class NoCopy:
            def __deepcopy__(self, memo):
                raise TypeError("no")
        with self.assertRaises(TypeError):
            e.complete("k", [NoCopy()])
        self.assertEqual(e.state("k"), "requested")


N = 16
ROUNDS = 40


def run_threads(fns):
    """Start all callables behind a barrier; return results/exceptions in order."""
    bar = threading.Barrier(len(fns))
    out = [None] * len(fns)

    def w(i, f):
        bar.wait()
        try:
            out[i] = ("ok", f())
        except BaseException as ex:  # noqa
            out[i] = ("err", ex)
    ts = [threading.Thread(target=w, args=(i, f)) for i, f in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
        assert not t.is_alive(), "deadlock"
    return out


class TestConcurrency(unittest.TestCase):
    def test_same_request_one_notify(self):
        for _ in range(ROUNDS):
            e, _, ev = make()
            out = run_threads([lambda: e.request("k", "d")] * N)
            self.assertEqual([o for o in out], [("ok", True)] * N)
            self.assertEqual(kinds(ev), [("requested", "k")])

    def test_conflicting_datasets_exactly_one_wins(self):
        for _ in range(ROUNDS):
            e, _, ev = make()
            out = run_threads([(lambda i=i: e.request("k", "d%d" % (i % 4))) for i in range(N)])
            wins = [i for i, o in enumerate(out) if o == ("ok", True)]
            errs = [o for o in out if o[0] == "err"]
            self.assertTrue(all(isinstance(o[1], ValueError) for o in errs))
            winner = "d%d" % (wins[0] % 4)
            self.assertEqual(sorted(i % 4 for i in wins), [wins[0] % 4] * len(wins))  # all same dataset
            self.assertEqual(len(wins) + len(errs), N)
            self.assertEqual(kinds(ev), [("requested", "k")])
            self.assertTrue(winner.startswith("d"))

    def test_equal_complete_one_ready(self):
        for _ in range(ROUNDS):
            e, _, ev = make()
            e.request("k", "d")
            out = run_threads([(lambda: e.complete("k", [1, 2, 3]))] * N)
            self.assertEqual(out, [("ok", True)] * N)
            self.assertEqual(kinds(ev), [("requested", "k"), ("ready", "k")])

    def test_different_complete_one_wins_rows_never_mixed(self):
        for _ in range(ROUNDS):
            e, _, ev = make()
            e.request("k", "d")
            out = run_threads([(lambda i=i: e.complete("k", [i, i])) for i in range(N)])
            oks = [i for i, o in enumerate(out) if o == ("ok", True)]
            self.assertEqual(len(oks), 1)
            self.assertTrue(all(isinstance(o[1], ValueError) for i, o in enumerate(out) if i != oks[0]))
            self.assertEqual(e.fetch("k"), [oks[0], oks[0]])
            self.assertEqual(sum(1 for k, _ in kinds(ev) if k == "ready"), 1)

    def test_fetch_one_download_all_same_rows(self):
        for _ in range(ROUNDS):
            e, _, ev = make()
            e.request("k", "d")
            e.complete("k", [[1], [2]])
            out = run_threads([(lambda: e.fetch("k"))] * N)
            self.assertEqual(out, [("ok", [[1], [2]])] * N)
            self.assertEqual([k for k, _ in kinds(ev)].count("downloaded"), 1)

    def test_fetch_with_intermittent_notify_failure(self):
        # first notify("downloaded") raises; exactly one fetch fails and is rolled back,
        # exactly one later fetch counts as the first download
        for _ in range(ROUNDS):
            calls, lock = [], threading.Lock()

            def n(ev):
                with lock:
                    calls.append(ev["kind"])
                    first = calls.count("downloaded") == 1
                if ev["kind"] == "downloaded" and first:
                    raise Boom("once")
            e = Exports(clock=Clock(), notify=n, ttl=10)
            e.request("k", "d")
            e.complete("k", [1])
            out = run_threads([(lambda: e.fetch("k"))] * N)
            errs = [o for o in out if o[0] == "err"]
            self.assertEqual(len(errs), 1)
            self.assertIsInstance(errs[0][1], Boom)
            self.assertEqual([o for o in out if o[0] == "ok"], [("ok", [1])] * (N - 1))
            self.assertEqual(calls.count("downloaded"), 2)  # 1 rolled back + 1 real
            self.assertEqual(e.state("k"), "ready")

    def test_complete_vs_fetch_never_serves_partial(self):
        for _ in range(ROUNDS):
            e, _, _ = make()
            e.request("k", "d")
            rows = [[i] * 50 for i in range(50)]
            fns = [lambda: e.complete("k", rows)] + [(lambda: e.fetch("k")) for _ in range(N)]
            out = run_threads(fns)
            for o in out[1:]:
                self.assertIn(o, (("ok", None), ("ok", rows)))

    def test_expiry_race_never_serves_expired(self):
        # clock advances 1 per reading; rows may be served only if the reading used was < exp
        for _ in range(ROUNDS):
            lock, tl = threading.Lock(), threading.local()
            t = [100]

            def clock():
                with lock:
                    t[0] += 1
                    tl.last = t[0]
                    return t[0]
            e = Exports(clock=clock, ttl=10)
            e.request("k", "d")
            e.complete("k", [1])
            exp = tl.last + 10  # completion reading + ttl

            def f():
                r = e.fetch("k")
                return (tl.last, r)
            out = run_threads([f] * 30)
            served = [o[1] for o in out]
            for used, r in served:
                self.assertEqual(r is not None, used < exp, (used, exp))
            self.assertTrue(any(r is None for _, r in served))  # boundary really crossed
            self.assertIsNone(e.state("k"))

    def test_slow_hash_widens_race_window(self):
        # str subclass whose hash yields: a dict lookup and the following write interleave
        # across threads unless the whole call is atomic
        import time as _t

        class SlowKey(str):
            def __hash__(self):
                _t.sleep(0.002)
                return str.__hash__(self)
        for _ in range(5):
            ev, lk = [], threading.Lock()

            def n(x):
                with lk:
                    ev.append(x["kind"])
            e = Exports(clock=Clock(), notify=n, ttl=10)
            k = SlowKey("k")
            run_threads([lambda: e.request(k, "d")] * 8)
            run_threads([lambda: e.complete(k, [1])] * 8)
            run_threads([lambda: e.fetch(k)] * 8)
            self.assertEqual(ev, ["requested", "ready", "downloaded"])

    def test_many_keys_isolated(self):
        e, _, ev = make()
        keys = ["k%d" % i for i in range(N)]
        run_threads([(lambda k=k: e.request(k, "ds-" + k)) for k in keys])
        run_threads([(lambda k=k: e.complete(k, [k])) for k in keys])
        out = run_threads([(lambda k=k: e.fetch(k)) for k in keys])
        self.assertEqual(out, [("ok", [k]) for k in keys])
        self.assertEqual(len(ev), 3 * N)

    def test_reentrant_notify_calls_state_and_fetch(self):
        holder = {}
        got = []

        def n(ev):
            got.append(holder["e"].state(ev["key"]))
            if ev["kind"] == "ready":
                holder["e"].request(ev["key"], "d")  # re-entrant no-op
        e = Exports(clock=Clock(), notify=n, ttl=10)
        holder["e"] = e
        out = run_threads([lambda: (e.request("k", "d"), e.complete("k", [1]), e.fetch("k"))])
        self.assertEqual(out[0][0], "ok")
        self.assertEqual(got, ["requested", "ready", "ready"])


if __name__ == "__main__":
    unittest.main()
