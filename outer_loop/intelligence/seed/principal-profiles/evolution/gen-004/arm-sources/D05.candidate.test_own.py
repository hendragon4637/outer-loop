import copy, hashlib, json, subprocess, sys, threading, unittest
from flags import FlagStore


def bucket(name, u):
    return int(hashlib.sha256(f"{name}:{u}".encode()).hexdigest()[:8], 16) % 10000


def users_with_bucket(name, b, n=1):
    out, i = [], 0
    while len(out) < n:
        if bucket(name, f"u{i}") == b:
            out.append(f"u{i}")
        i += 1
    return out


class Boom(Exception):
    pass


def exploding_iter():
    yield "ok"
    raise Boom()


class T(unittest.TestCase):
    def store(self):
        s = FlagStore()
        s.define("a", rollout=50)
        s.define("b", rollout=100, depends_on="a", allow=["vip"], deny=["bad"])
        return s

    # R1
    def test_define_invalid(self):
        s = FlagStore()
        s.define("a")
        before = s.snapshot()
        bad = [dict(name=""), dict(name=3), dict(name="x", rollout=True), dict(name="x", rollout=float("nan")),
               dict(name="x", rollout=-0.01), dict(name="x", rollout=100.01), dict(name="x", rollout="5"),
               dict(name="x", enabled=1), dict(name="x", depends_on="x"), dict(name="x", depends_on="nope"),
               dict(name="x", allow="abc"), dict(name="x", deny=b"ab"), dict(name="x", allow=[""]),
               dict(name="x", allow=[1]), dict(name="x", allow=5), dict(name="x", rollout=float("inf"))]
        for kw in bad:
            with self.assertRaises(ValueError, msg=kw):
                s.define(**kw)
        self.assertEqual(s.snapshot(), before)

    def test_cycle(self):
        s = self.store()
        before = s.snapshot()
        with self.assertRaises(ValueError):
            s.define("a", depends_on="b")
        self.assertEqual(s.snapshot(), before)
        s.define("a", depends_on=None, rollout=7)  # replacing is fine
        self.assertEqual(s.snapshot()["flags"]["a"]["rollout"], 7)

    # R2 / E3
    def test_boundaries(self):
        s = FlagStore()
        for r in (0, 100, 0.0, 100.0, 0.01):
            s.define("f", rollout=r)
        for r in (-0.01, 100.01):
            with self.assertRaises(ValueError):
                s.define("f", rollout=r)
        s.define("f", rollout=12.34)  # threshold 1234
        lo = users_with_bucket("f", 1233)[0]
        eq = users_with_bucket("f", 1234)[0]
        hi = users_with_bucket("f", 1235)[0]
        self.assertTrue(s.evaluate("f", lo))
        self.assertFalse(s.evaluate("f", eq))
        self.assertFalse(s.evaluate("f", hi))
        s.set_rollout("f", 100)
        self.assertTrue(all(s.evaluate("f", f"z{i}") for i in range(200)))
        s.set_rollout("f", 0)
        self.assertFalse(any(s.evaluate("f", f"z{i}") for i in range(200)))
        s.define("f", rollout=0, allow=["vip"], deny=["no"])
        self.assertTrue(s.evaluate("f", "vip"))

    def test_bucket_9999_and_100(self):
        s = FlagStore()
        s.define("f", rollout=100)
        u = users_with_bucket("f", 9999)[0]
        self.assertTrue(s.evaluate("f", u))
        s.set_rollout("f", 99.99)
        self.assertFalse(s.evaluate("f", u))

    def test_kill_switch_and_order(self):
        s = self.store()
        s.define("a", rollout=100, allow=["vip"])
        self.assertTrue(s.evaluate("b", "vip"))
        self.assertFalse(s.evaluate("b", "bad"))
        self.assertEqual(s.set_enabled("b", False), True)
        self.assertFalse(s.evaluate("b", "vip"))
        s.set_enabled("b", True)
        s.set_enabled("a", False)  # dependency off -> dependent off even for allow
        self.assertFalse(s.evaluate("b", "vip"))

    def test_dependency_uses_own_rules(self):
        s = FlagStore()
        s.define("a", rollout=0)
        s.define("b", rollout=100, depends_on="a")
        self.assertFalse(s.evaluate("b", "u1"))
        s.define("a", rollout=0, allow=["u1"])
        self.assertTrue(s.evaluate("b", "u1"))
        s.define("a", rollout=100, deny=["u1"])
        self.assertFalse(s.evaluate("b", "u1"))

    def test_evaluate_never_raises(self):
        s = self.store()
        for n, u in [("zz", "u"), ("a", ""), ("a", None), ("a", 5), ("a", b"x"), (None, "u"),
                     ([], "u"), ("a", ["x"]), ("a", "\ud800"), ({}, {})]:
            self.assertIsInstance(s.evaluate(n, u), bool)
            if n != "a" or u == "\ud800":
                self.assertFalse(s.evaluate(n, u) and n != "a")

    def test_deep_chain(self):
        s = FlagStore()
        s.define("f0", rollout=100)
        for i in range(1, 3000):
            s.define(f"f{i}", rollout=100, depends_on=f"f{i-1}")
        self.assertTrue(s.evaluate("f2999", "u"))

    # E2 ambiguities
    def test_allow_and_deny_overlap_denies(self):
        s = FlagStore()
        s.define("f", rollout=100, allow=["u"], deny=["u"])
        self.assertFalse(s.evaluate("f", "u"))
        self.assertTrue(s.evaluate("f", "w"))
        s.define("f", rollout=0, allow=["u"], deny=[])  # other reading: allow-only
        self.assertTrue(s.evaluate("f", "u"))

    def test_remove(self):
        s = self.store()
        before = s.snapshot()
        with self.assertRaises(ValueError):
            s.remove("a")  # b depends on a
        self.assertEqual(s.snapshot(), before)
        with self.assertRaises(ValueError):
            s.remove("nope")
        s.remove("b")
        s.remove("a")
        self.assertEqual(s.snapshot(), {"version": 1, "flags": {}})
        self.assertFalse(s.evaluate("a", "u"))

    def test_load_invalid_keeps_store(self):
        s = self.store()
        before = s.snapshot()
        good = copy.deepcopy(before)
        cases = []
        def mut(f):
            c = copy.deepcopy(good); f(c); cases.append(c)
        mut(lambda c: c.update(version=2))
        mut(lambda c: c.update(version=True))
        mut(lambda c: c.pop("version"))
        mut(lambda c: c.update(extra=1))
        mut(lambda c: c["flags"]["b"].update(depends_on="ghost"))
        mut(lambda c: c["flags"]["b"].update(depends_on="b"))
        mut(lambda c: c["flags"]["a"].update(depends_on="b"))  # cycle
        mut(lambda c: c["flags"]["a"].update(rollout=101))  # valid flag b first, a invalid
        mut(lambda c: c["flags"]["b"].update(rollout=True))
        mut(lambda c: c["flags"]["b"].update(allow="vip"))
        mut(lambda c: c["flags"]["b"].pop("deny"))
        mut(lambda c: c["flags"]["b"].update(zzz=1))
        mut(lambda c: c["flags"].update({"": good["flags"]["a"]}))
        mut(lambda c: c["flags"].update(c=None))
        mut(lambda c: c.update(flags=[]))
        cases += [None, [], "x", {}]
        for c in cases:
            with self.assertRaises(ValueError, msg=str(c)[:80]):
                s.load(c)
            self.assertEqual(s.snapshot(), before)

    # E4 atomicity: failure injected between validate/build steps
    def test_atomic_define_midway_failure(self):
        s = self.store()
        before = s.snapshot()
        with self.assertRaises(ValueError):
            s.define("n", rollout=10, allow=exploding_iter())
        with self.assertRaises(ValueError):
            s.define("a", rollout=1, deny=exploding_iter())
        self.assertEqual(s.snapshot(), before)

    def test_atomic_load_midway_failure(self):
        s = self.store()
        before = s.snapshot()
        snap = {"version": 1, "flags": {
            "x": {"rollout": 1, "enabled": True, "depends_on": None, "allow": [], "deny": []},
            "y": {"rollout": 1, "enabled": True, "depends_on": None, "allow": exploding_iter(), "deny": []}}}
        with self.assertRaises(ValueError):
            s.load(snap)
        self.assertEqual(s.snapshot(), before)
        # failure injected while walking the validated records (second pass)
        import flags
        orig = flags._check_cycle
        flags._check_cycle = lambda *a: (_ for _ in ()).throw(Boom())
        try:
            good = copy.deepcopy(before)
            with self.assertRaises(Boom):
                s.load(good)
        finally:
            flags._check_cycle = orig
        self.assertEqual(s.snapshot(), before)

    def test_atomic_define_cycle_check_failure(self):
        import flags
        s = self.store()
        before = s.snapshot()
        orig = flags._check_cycle
        flags._check_cycle = lambda *a: (_ for _ in ()).throw(Boom())
        try:
            with self.assertRaises(Boom):
                s.define("c", depends_on="a")
        finally:
            flags._check_cycle = orig
        self.assertEqual(s.snapshot(), before)

    def test_set_changes(self):
        s = self.store()
        self.assertEqual(s.set_rollout("a", 75), 50)
        self.assertEqual(s.set_rollout("a", 50), 75)
        self.assertIs(s.set_enabled("a", False), True)
        before = s.snapshot()
        for fn, args in [(s.set_rollout, ("a", 101)), (s.set_rollout, ("a", True)), (s.set_rollout, ("zz", 1)),
                         (s.set_rollout, ("a", float("nan"))), (s.set_enabled, ("a", 1)), (s.set_enabled, ("zz", True)),
                         (s.set_rollout, (None, 1))]:
            with self.assertRaises(ValueError):
                fn(*args)
        self.assertEqual(s.snapshot(), before)

    def test_monotonic_rollout(self):
        s = FlagStore()
        s.define("f", rollout=10)
        us = [f"u{i}" for i in range(3000)]
        on = {u for u in us if s.evaluate("f", u)}
        s.set_rollout("f", 40)
        on2 = {u for u in us if s.evaluate("f", u)}
        self.assertTrue(on <= on2 and len(on2) > len(on))
        self.assertTrue(0.3 < len(on2) / 3000 < 0.5)

    # R5 / E1
    def test_snapshot_roundtrip_and_isolation(self):
        s = self.store()
        s.define("c", rollout=33.335, depends_on="b", allow=["z", "a"], deny=["q"])
        snap = s.snapshot()
        self.assertEqual(snap["flags"]["c"]["allow"], ["a", "z"])
        r = FlagStore()
        r.define("old")
        r.load(json.loads(json.dumps(snap)))
        for f in ("a", "b", "c", "old"):
            for i in range(500):
                self.assertEqual(s.evaluate(f, f"u{i}"), r.evaluate(f, f"u{i}"))
        snap["flags"]["a"]["rollout"] = 0
        snap["flags"]["b"]["allow"].append("hack")
        self.assertEqual(s.snapshot()["flags"]["a"]["rollout"], 50)
        self.assertFalse(s.evaluate("b", "hack"))
        s.load(r.snapshot())
        r.set_rollout("a", 1)
        self.assertEqual(s.snapshot()["flags"]["a"]["rollout"], 50)

    def test_rollback_by_snapshot(self):
        s = self.store()
        snap = json.loads(json.dumps(s.snapshot()))
        us = [f"u{i}" for i in range(500)]
        a0 = [s.evaluate("a", u) for u in us]
        prev = s.set_rollout("a", 90)
        self.assertNotEqual(a0, [s.evaluate("a", u) for u in us])
        s.load(snap)
        self.assertEqual(a0, [s.evaluate("a", u) for u in us])
        s.set_rollout("a", 90)
        s.set_rollout("a", prev)
        self.assertEqual(a0, [s.evaluate("a", u) for u in us])

    def test_stable_across_processes(self):
        code = ("from flags import FlagStore;s=FlagStore();s.define('f',rollout=37.5);"
                "print(''.join('1' if s.evaluate('f',f'u{i}') else '0' for i in range(300)))")
        outs = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                               env={"PYTHONHASHSEED": str(k), "PATH": ""}).stdout for k in (1, 2, 3)}
        self.assertEqual(len(outs), 1)
        s = FlagStore(); s.define("f", rollout=37.5)
        here = "".join("1" if s.evaluate("f", f"u{i}") else "0" for i in range(300)) + "\n"
        self.assertEqual(outs, {here})

    # R6
    def test_concurrency(self):
        s = FlagStore()
        s.define("base", rollout=100)
        s.define("dep", rollout=100, depends_on="base")
        errs, stop = [], threading.Event()

        def writer():
            i = 0
            while not stop.is_set():
                i += 1
                try:
                    s.define("base", rollout=i % 101)
                    s.set_enabled("dep", i % 2 == 0)
                    s.load(s.snapshot())
                except Exception as e:
                    errs.append(e)

        def reader():
            while not stop.is_set():
                try:
                    r = s.evaluate("dep", "u1")
                    assert isinstance(r, bool)
                    snap = s.snapshot()
                    assert set(snap["flags"]) == {"base", "dep"}
                except Exception as e:
                    errs.append(e)

        ts = [threading.Thread(target=writer) for _ in range(2)] + [threading.Thread(target=reader) for _ in range(4)]
        for t in ts: t.start()
        threading.Event().wait(1.0)
        stop.set()
        for t in ts: t.join()
        self.assertEqual(errs, [])


if __name__ == "__main__":
    unittest.main()
