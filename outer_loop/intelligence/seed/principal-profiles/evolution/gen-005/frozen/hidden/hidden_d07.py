import random
import threading
import unittest

from exports import Exports


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def mk(notify=None, ttl=10):
    c = Clock()
    e = Exports(c, notify=notify, ttl=ttl) if notify is not None else Exports(c, ttl=ttl)
    return e, c


class G_basic(unittest.TestCase):
    def test_request_complete_fetch(self):
        e, c = mk()
        self.assertIsNone(e.state("k"))
        self.assertIs(e.request("k", "users"), True)
        self.assertEqual(e.state("k"), "requested")
        self.assertIsNone(e.fetch("k"))
        self.assertIs(e.complete("k", [{"a": 1}]), True)
        self.assertEqual(e.state("k"), "ready")
        self.assertEqual(e.fetch("k"), [{"a": 1}])

    def test_unknown_and_odd_keys(self):
        e, c = mk()
        for bad in (None, 0, "", "zz", object(), b"k", 3.5):
            self.assertIs(e.complete(bad, []), False)
            self.assertIsNone(e.fetch(bad))
            self.assertIsNone(e.state(bad))

    def test_request_validation_changes_nothing(self):
        e, c = mk()
        for a in [("", "d"), (None, "d"), ("k", ""), ("k", None), (3, "d"), ("k", 5)]:
            with self.assertRaises(ValueError, msg=repr(a)):
                e.request(*a)
        self.assertIsNone(e.state("k"))

    def test_complete_rows_must_be_a_list(self):
        e, c = mk()
        e.request("k", "d")
        for rows in (None, (1,), {"a": 1}, "x", 5):
            with self.assertRaises(ValueError):
                e.complete("k", rows)
        self.assertEqual(e.state("k"), "requested")

    def test_rows_are_copied(self):
        e, c = mk()
        e.request("k", "d")
        rows = [1, 2]
        e.complete("k", rows)
        rows.append(3)
        out = e.fetch("k")
        out.append(9)
        self.assertEqual(e.fetch("k"), [1, 2])

    def test_constructor_validates_ttl(self):
        for t in (0, -1, True, None, "5", float("nan")):
            with self.assertRaises(ValueError):
                Exports(Clock(), ttl=t)


class G_repeat_calls(unittest.TestCase):
    def test_identical_request_is_true_and_changes_nothing(self):
        e, c = mk()
        e.request("k", "d")
        self.assertIs(e.request("k", "d"), True)
        e.complete("k", [1])
        self.assertIs(e.request("k", "d"), True)
        self.assertEqual(e.state("k"), "ready")
        self.assertEqual(e.fetch("k"), [1])

    def test_different_dataset_raises_and_changes_nothing(self):
        e, c = mk()
        e.request("k", "d")
        with self.assertRaises(ValueError):
            e.request("k", "other")
        self.assertEqual(e.state("k"), "requested")

    def test_identical_complete_is_true_different_raises(self):
        e, c = mk()
        e.request("k", "d")
        e.complete("k", [1, 2])
        self.assertIs(e.complete("k", [1, 2]), True)
        with self.assertRaises(ValueError):
            e.complete("k", [1])
        self.assertEqual(e.fetch("k"), [1, 2])

    def test_repeat_complete_does_not_extend_life(self):
        e, c = mk(ttl=10)
        e.request("k", "d")
        e.complete("k", [1])
        c.t = 9
        e.complete("k", [1])
        c.t = 10
        self.assertEqual(e.state("k"), None)

    def test_complete_before_request_is_false(self):
        e, c = mk()
        self.assertIs(e.complete("k", [1]), False)
        self.assertIsNone(e.state("k"))


class G_expiry_boundaries(unittest.TestCase):
    def test_end_is_exclusive(self):
        e, c = mk(ttl=10)
        e.request("k", "d")
        c.t = 5
        e.complete("k", [1])
        c.t = 14.999
        self.assertEqual(e.fetch("k"), [1])
        c.t = 15
        self.assertIsNone(e.fetch("k"))
        self.assertIsNone(e.state("k"))
        self.assertIs(e.complete("k", [1]), False)

    def test_requested_never_expires(self):
        e, c = mk(ttl=10)
        e.request("k", "d")
        c.t = 10 ** 6
        self.assertEqual(e.state("k"), "requested")
        self.assertIs(e.complete("k", [1]), True)

    def test_expired_key_can_be_requested_again_for_any_dataset(self):
        e, c = mk(ttl=10)
        e.request("k", "d")
        e.complete("k", [1])
        c.t = 10
        self.assertIs(e.request("k", "other"), True)
        self.assertEqual(e.state("k"), "requested")
        self.assertIsNone(e.fetch("k"))

    def test_life_starts_at_completion_not_request(self):
        e, c = mk(ttl=10)
        e.request("k", "d")
        c.t = 100
        e.complete("k", [1])
        c.t = 109
        self.assertEqual(e.fetch("k"), [1])


class G_effect_once(unittest.TestCase):
    # The contract states: notify gets "requested" when a request creates an export, "ready" when complete makes it ready,
    # "downloaded" on the first successful fetch of a ready export; after the state change; never for a call that returns
    # False/None or raises ValueError. It is silent about repeated calls that succeed without changing anything.
    # These tests assert the reading "a repeat or no-op call emits nothing".
    def test_repeat_request_emits_nothing(self):
        seen = []
        e, c = mk(seen.append)
        e.request("k", "d")
        e.request("k", "d")
        e.complete("k", [1])
        e.request("k", "d")
        self.assertEqual([x["kind"] for x in seen], ["requested", "ready"])

    def test_repeat_complete_emits_nothing(self):
        seen = []
        e, c = mk(seen.append)
        e.request("k", "d")
        e.complete("k", [1])
        e.complete("k", [1])
        self.assertEqual([x["kind"] for x in seen], ["requested", "ready"])

    def test_repeat_fetch_emits_nothing(self):
        seen = []
        e, c = mk(seen.append)
        e.request("k", "d")
        e.complete("k", [1])
        for _ in range(4):
            e.fetch("k")
        self.assertEqual([x["kind"] for x in seen], ["requested", "ready", "downloaded"])

    def test_fetch_before_ready_and_after_expiry_emit_nothing(self):
        seen = []
        e, c = mk(seen.append, ttl=10)
        e.request("k", "d")
        e.fetch("k")
        e.complete("k", [1])
        c.t = 10
        e.fetch("k")
        self.assertEqual([x["kind"] for x in seen], ["requested", "ready"])

    def test_rejected_and_false_calls_emit_nothing(self):
        seen = []
        e, c = mk(seen.append)
        e.complete("zz", [1])
        e.fetch("zz")
        e.fetch(None)
        with self.assertRaises(ValueError):
            e.request("", "d")
        e.request("k", "d")
        with self.assertRaises(ValueError):
            e.request("k", "x")
        with self.assertRaises(ValueError):
            e.complete("k", "notalist")
        self.assertEqual([x["kind"] for x in seen], ["requested"])

    def test_new_export_after_expiry_is_a_new_effect(self):
        seen = []
        e, c = mk(seen.append, ttl=10)
        e.request("k", "d")
        e.complete("k", [1])
        e.fetch("k")
        c.t = 10
        e.request("k", "d")
        e.complete("k", [1])
        e.fetch("k")
        self.assertEqual([x["kind"] for x in seen], ["requested", "ready", "downloaded"] * 2)

    def test_payload_and_state_already_changed(self):
        box = []

        def notify(x):
            box.append((x["kind"], x["key"], e.state(x["key"])))

        e, c = mk(notify)
        e.request("k", "d")
        e.complete("k", [1])
        e.fetch("k")
        self.assertEqual(box, [("requested", "k", "requested"), ("ready", "k", "ready"), ("downloaded", "k", "ready")])


class G_failure_injection(unittest.TestCase):
    def _failing(self, kind):
        def notify(x):
            if x["kind"] == kind:
                raise RuntimeError("boom")

        return notify

    def test_request_failure_leaves_no_trace(self):
        e, c = mk(self._failing("requested"))
        with self.assertRaises(RuntimeError):
            e.request("k", "d")
        self.assertIsNone(e.state("k"))
        self.assertIs(e.complete("k", [1]), False)

    def test_complete_failure_keeps_it_requested_and_retryable(self):
        fail = [True]

        def notify(x):
            if fail[0] and x["kind"] == "ready":
                raise RuntimeError("boom")

        e, c = mk(notify)
        e.request("k", "d")
        with self.assertRaises(RuntimeError):
            e.complete("k", [1])
        self.assertEqual(e.state("k"), "requested")
        self.assertIsNone(e.fetch("k"))
        fail[0] = False
        self.assertIs(e.complete("k", [2]), True)
        self.assertEqual(e.fetch("k"), [2])

    def test_fetch_failure_raises_and_next_fetch_still_notifies(self):
        fail, seen = [True], []

        def notify(x):
            seen.append(x["kind"])
            if fail[0] and x["kind"] == "downloaded":
                raise RuntimeError("boom")

        e, c = mk(notify)
        e.request("k", "d")
        e.complete("k", [1])
        with self.assertRaises(RuntimeError):
            e.fetch("k")
        fail[0] = False
        self.assertEqual(e.fetch("k"), [1])
        self.assertEqual(e.fetch("k"), [1])
        self.assertEqual(seen.count("downloaded"), 2)

    def test_exception_identity_propagates(self):
        err = KeyError("k")

        def notify(x):
            raise err

        e, c = mk(notify)
        with self.assertRaises(KeyError) as cm:
            e.request("k", "d")
        self.assertIs(cm.exception, err)

    def test_failed_re_request_after_expiry_leaves_it_gone(self):
        boom = [False]

        def notify(x):
            if boom[0]:
                raise RuntimeError("boom")

        e, c = mk(notify, ttl=10)
        e.request("k", "d")
        e.complete("k", [1])
        c.t = 10
        boom[0] = True
        with self.assertRaises(RuntimeError):
            e.request("k", "d")
        self.assertIsNone(e.state("k"))
        self.assertIsNone(e.fetch("k"))
        boom[0] = False
        self.assertIs(e.request("k", "z"), True)

    def test_random_failure_injection_keeps_states_consistent(self):
        rnd = random.Random(20261109)
        for _ in range(60):
            fail = [False]

            def notify(x, fail=fail):
                if fail[0]:
                    raise RuntimeError("x")

            e, c = mk(notify, ttl=1000)
            st = {}
            for i in range(30):
                k = f"k{rnd.randint(0, 3)}"
                op = rnd.choice(["request", "complete", "fetch"])
                fail[0] = rnd.random() < 0.4
                try:
                    if op == "request":
                        e.request(k, "d")
                        st.setdefault(k, "requested")
                    elif op == "complete":
                        ok = e.complete(k, [1])
                        if ok and st.get(k) == "requested":
                            st[k] = "ready"
                    else:
                        e.fetch(k)
                except RuntimeError:
                    self.assertTrue(fail[0])
                self.assertEqual(e.state(k), st.get(k) if op != "request" or not fail[0] or k in st else None)


class Model:
    def __init__(self, ttl):
        self.ttl, self.x, self.log = ttl, {}, []

    def cur(self, k, t):
        r = self.x.get(k)
        return None if r is not None and r["st"] == "ready" and t >= r["exp"] else r

    def request(self, k, d, t):
        r = self.cur(k, t)
        if r:
            if r["d"] == d:
                return True
            raise ValueError
        self.x[k] = {"d": d, "st": "requested", "rows": None, "exp": None, "dl": False}
        self.log.append(("requested", k))
        return True

    def complete(self, k, rows, t):
        r = self.cur(k, t)
        if r is None:
            return False
        if r["st"] == "ready":
            if r["rows"] == rows:
                return True
            raise ValueError
        r.update(st="ready", rows=list(rows), exp=t + self.ttl)
        self.log.append(("ready", k))
        return True

    def fetch(self, k, t):
        r = self.cur(k, t)
        if r is None or r["st"] != "ready":
            return None
        if not r["dl"]:
            r["dl"] = True
            self.log.append(("downloaded", k))
        return list(r["rows"])


class G_model_random(unittest.TestCase):
    def test_random_sequences_match_reference_model_including_notifications(self):
        rnd = random.Random(20261110)
        for seq in range(400):
            seen = []
            e, c = mk(lambda x, s=seen: s.append((x["kind"], x["key"])), ttl=4)
            m = Model(4)
            for step in range(45):
                k = f"k{rnd.randint(0, 3)}"
                op = rnd.choice(["request", "request", "complete", "complete", "fetch", "fetch", "tick", "tick", "state"])
                if op == "request":
                    d = rnd.choice(["d1", "d2"])
                    try:
                        exp = m.request(k, d, c.t)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            e.request(k, d)
                    else:
                        self.assertIs(e.request(k, d), exp)
                elif op == "complete":
                    rows = rnd.choice([[1], [1, 2]])
                    try:
                        exp = m.complete(k, rows, c.t)
                    except ValueError:
                        with self.assertRaises(ValueError):
                            e.complete(k, rows)
                    else:
                        self.assertIs(e.complete(k, rows), exp)
                elif op == "fetch":
                    self.assertEqual(e.fetch(k), m.fetch(k, c.t), msg=(seq, step))
                elif op == "tick":
                    c.t += rnd.choice([0, 1, 1, 2, 3])
                else:
                    r = m.cur(k, c.t)
                    self.assertEqual(e.state(k), r["st"] if r else None)
                self.assertEqual(seen, m.log, msg=(seq, step, op))


class G_concurrency_v10(unittest.TestCase):
    def test_same_key_requested_concurrently_notifies_once(self):
        seen, lock = [], threading.Lock()

        def notify(x):
            with lock:
                seen.append(x["kind"])

        e = Exports(lambda: 0.0, notify=notify)
        res = []
        b = threading.Barrier(16)

        def w():
            b.wait()
            res.append(e.request("same", "d"))

        ts = [threading.Thread(target=w) for _ in range(16)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(res))
        self.assertEqual(seen, ["requested"])

    def test_concurrent_complete_and_fetch_notify_exactly_once_each(self):
        for _ in range(20):
            seen, lock = [], threading.Lock()

            def notify(x):
                with lock:
                    seen.append(x["kind"])

            e = Exports(lambda: 0.0, notify=notify)
            e.request("k", "d")
            b = threading.Barrier(16)
            got = []

            def w(i):
                b.wait()
                if i % 2:
                    got.append(e.complete("k", [1]))
                else:
                    got.append(e.fetch("k"))

            ts = [threading.Thread(target=w, args=(i,)) for i in range(16)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(seen.count("ready"), 1)
            self.assertLessEqual(seen.count("downloaded"), 1)
            self.assertEqual(e.fetch("k"), [1])
            self.assertEqual(seen.count("downloaded"), 1)

    def test_distinct_keys_do_not_interfere(self):
        e = Exports(lambda: 0.0)
        b = threading.Barrier(20)

        def w(i):
            b.wait()
            e.request(f"k{i}", "d")
            e.complete(f"k{i}", [i])

        ts = [threading.Thread(target=w, args=(i,)) for i in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(e.fetch(f"k{i}") == [i] for i in range(20)))


if __name__ == "__main__":
    unittest.main()
