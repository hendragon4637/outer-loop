import hashlib, json, subprocess, sys, threading, unittest
from flags import FlagStore


def bucket(n, u):
    return int(hashlib.sha256(f"{n}:{u}".encode()).hexdigest()[:8], 16) % 10000


def users(n=3000):
    return [f"u{i}" for i in range(n)]


class T(unittest.TestCase):
    def test_define_validation(self):
        s = FlagStore()
        bad = [dict(name=""), dict(name=1), dict(rollout=True), dict(rollout=float("nan")),
               dict(rollout=-0.01), dict(rollout=100.01), dict(rollout="5"), dict(enabled=1),
               dict(depends_on="nope"), dict(depends_on="f"), dict(allow="abc"), dict(allow=b"x"),
               dict(allow=[""]), dict(allow=[1]), dict(deny=None), dict(deny=5), dict(rollout=float("inf"))]
        for kw in bad:
            kw.setdefault("name", "f")
            with self.assertRaises(ValueError, msg=kw):
                s.define(**kw)
        self.assertEqual(s.snapshot()["flags"], {})
        for r in (0, 100, 0.01, 99.99):
            s.define("f", rollout=r)

    def test_cycle(self):
        s = FlagStore()
        s.define("a"); s.define("b", depends_on="a"); s.define("c", depends_on="b")
        before = s.snapshot()
        with self.assertRaises(ValueError):
            s.define("a", depends_on="c")
        with self.assertRaises(ValueError):
            s.define("b", depends_on="c")
        self.assertEqual(s.snapshot(), before)

    def test_bucketing_formula_and_boundary(self):
        s = FlagStore()
        s.define("f", rollout=50)
        for u in users(500):
            self.assertEqual(s.evaluate("f", u), bucket("f", u) < 5000)
        # equality excluded, threshold-1 included
        u = next(x for x in users(20000) if bucket("g", x) == bucket("g", x))
        b = bucket("g", u)
        for thr, expect in ((b, False), (b + 1, True)):
            s.define("g", rollout=thr / 100)
            self.assertEqual(s.evaluate("g", u), expect, (b, thr))

    def test_monotonic_rollout(self):
        s = FlagStore(); s.define("f")
        prev = set()
        for r in (0, 1, 5, 10.5, 50, 99, 100):
            s.set_rollout("f", r)
            on = {u for u in users() if s.evaluate("f", u)}
            self.assertTrue(prev <= on)
            prev = on
        self.assertEqual(len(prev), 3000)

    def test_stable_across_process(self):
        s = FlagStore(); s.define("f", rollout=37)
        mine = [s.evaluate("f", u) for u in users(200)]
        code = ("from flags import FlagStore;s=FlagStore();s.define('f',rollout=37);"
                "print([s.evaluate('f','u%d'%i) for i in range(200)])")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             env={"PYTHONHASHSEED": "123", "PATH": ""}, cwd=".").stdout
        self.assertEqual(out.strip(), str(mine))

    def test_rollout_0_and_100(self):
        s = FlagStore()
        s.define("d"); s.define("f", rollout=0, allow=["a", "x"], deny=["x"])
        self.assertTrue(s.evaluate("f", "a"))
        self.assertFalse(s.evaluate("f", "x"))  # allow and deny: deny wins
        self.assertFalse(any(s.evaluate("f", u) for u in users(500)))
        s.define("h", rollout=100, deny=["bad"], depends_on="f")
        s.define("f", rollout=100, deny=["bad"])
        self.assertTrue(all(s.evaluate("h", u) for u in users(500) if u != "bad"))
        self.assertFalse(s.evaluate("h", "bad"))

    def test_kill_switch_and_order(self):
        s = FlagStore()
        s.define("f", rollout=100, allow=["a"])
        self.assertEqual(s.set_enabled("f", False), True)
        self.assertFalse(s.evaluate("f", "a")); self.assertFalse(s.evaluate("f", "b"))
        self.assertEqual(s.set_enabled("f", True), False)
        self.assertTrue(s.evaluate("f", "a"))

    def test_dependency(self):
        s = FlagStore()
        s.define("p", rollout=0, allow=["a"])
        s.define("c", rollout=100, depends_on="p")
        s.define("g", rollout=100, depends_on="c")
        self.assertTrue(s.evaluate("g", "a"))
        self.assertFalse(s.evaluate("g", "b"))
        s.set_enabled("p", False)
        self.assertFalse(s.evaluate("g", "a"))
        s.set_enabled("p", True)
        s.define("p", rollout=0, allow=["a"], deny=["a"])
        self.assertFalse(s.evaluate("g", "a"))

    def test_evaluate_never_raises(self):
        s = FlagStore(); s.define("f", rollout=100)
        for n, u in (("zz", "a"), ("f", ""), ("f", None), ("f", 5), ("f", b"a"), (None, "a"),
                     ([], "a"), ("f", "\ud800"), ("f", ["a"]), ("\ud800", "a")):
            r = s.evaluate(n, u)
            self.assertIs(r, False)
        self.assertIs(s.evaluate("f", "a"), True)

    def test_changes_return_previous_and_validate(self):
        s = FlagStore(); s.define("f", rollout=10)
        self.assertEqual(s.set_rollout("f", 20), 10)
        self.assertEqual(s.set_rollout("f", 20.5), 20)
        for bad in (-0.01, 100.01, True, float("nan"), "1", None):
            with self.assertRaises(ValueError):
                s.set_rollout("f", bad)
        with self.assertRaises(ValueError): s.set_rollout("nope", 1)
        with self.assertRaises(ValueError): s.set_enabled("nope", True)
        with self.assertRaises(ValueError): s.set_enabled("f", 1)
        self.assertEqual(s.snapshot()["flags"]["f"]["rollout"], 20.5)

    def test_remove(self):
        s = FlagStore(); s.define("p"); s.define("c", depends_on="p")
        with self.assertRaises(ValueError): s.remove("p")
        with self.assertRaises(ValueError): s.remove("ghost")
        s.remove("c"); s.remove("p")
        self.assertEqual(s.snapshot()["flags"], {})
        self.assertFalse(s.evaluate("p", "a"))

    def test_snapshot_shape_and_isolation(self):
        s = FlagStore(); s.define("p"); s.define("f", 12.5, False, "p", ["b", "a"], ["z", "y"])
        snap = s.snapshot()
        self.assertEqual(snap, {"version": 1, "flags": {
            "p": {"rollout": 0, "enabled": True, "depends_on": None, "allow": [], "deny": []},
            "f": {"rollout": 12.5, "enabled": False, "depends_on": "p", "allow": ["a", "b"], "deny": ["y", "z"]}}})
        json.dumps(snap)
        snap["flags"]["f"]["allow"].append("q"); snap["flags"]["p"]["rollout"] = 99; del snap["flags"]["f"]
        self.assertEqual(s.snapshot()["flags"]["f"]["allow"], ["a", "b"])
        self.assertEqual(s.snapshot()["flags"]["p"]["rollout"], 0)

    def test_roundtrip_and_restore_earlier(self):
        s = FlagStore()
        s.define("p", 70, allow=["a"], deny=["d"]); s.define("f", 33.33, depends_on="p", allow=["e"])
        early = json.loads(json.dumps(s.snapshot()))
        s.set_rollout("f", 90)
        t = FlagStore(); t.load(json.loads(json.dumps(s.snapshot())))
        for u in users(800) + ["a", "d", "e"]:
            for n in ("p", "f"):
                self.assertEqual(s.evaluate(n, u), t.evaluate(n, u))
        t.load(early)
        o = FlagStore(); o.define("p", 70, allow=["a"], deny=["d"]); o.define("f", 33.33, depends_on="p", allow=["e"])
        for u in users(800):
            self.assertEqual(t.evaluate("f", u), o.evaluate("f", u))
        self.assertEqual(t.snapshot(), o.snapshot())

    def test_load_invalid_changes_nothing(self):
        s = FlagStore(); s.define("keep", 5)
        before = s.snapshot()
        ok = lambda **k: {"rollout": 1, "enabled": True, "depends_on": None, "allow": [], "deny": [], **k}
        bads = [None, [], {}, {"version": 2, "flags": {}}, {"version": True, "flags": {}},
                {"version": 1}, {"version": 1, "flags": []}, {"version": 1, "flags": {}, "x": 1},
                {"version": 1, "flags": {"a": ok(), "b": ok(rollout=101)}},
                {"version": 1, "flags": {"a": ok(rollout=True)}},
                {"version": 1, "flags": {"a": ok(enabled="yes")}},
                {"version": 1, "flags": {"a": ok(depends_on="ghost")}},
                {"version": 1, "flags": {"a": ok(depends_on="a")}},
                {"version": 1, "flags": {"a": ok(depends_on="b"), "b": ok(depends_on="a")}},
                {"version": 1, "flags": {"a": ok(allow="abc")}},
                {"version": 1, "flags": {"a": ok(deny=[""])}},
                {"version": 1, "flags": {"a": {"rollout": 1}}},
                {"version": 1, "flags": {"a": ok(extra=1)}},
                {"version": 1, "flags": {"": ok()}}, {"version": 1, "flags": {1: ok()}}]
        for b in bads:
            with self.assertRaises(ValueError, msg=b):
                s.load(b)
            self.assertEqual(s.snapshot(), before)
        s.load({"version": 1, "flags": {"b": ok(depends_on="a"), "a": ok()}})
        self.assertEqual(set(s.snapshot()["flags"]), {"a", "b"})
        s.load({"version": 1, "flags": {}})
        self.assertEqual(s.snapshot()["flags"], {})

    def test_define_replaces_all_fields(self):
        s = FlagStore(); s.define("f", 50, False, None, ["a"], ["b"])
        s.define("f")
        self.assertEqual(s.snapshot()["flags"]["f"],
                         {"rollout": 0, "enabled": True, "depends_on": None, "allow": [], "deny": []})

    def test_generator_inputs(self):
        s = FlagStore(); s.define("f", allow=(x for x in "ab" if False) )
        s.define("f", allow=iter(["a", "b"]))
        self.assertEqual(s.snapshot()["flags"]["f"]["allow"], ["a", "b"])

    def test_concurrency(self):
        s = FlagStore(); s.define("p"); s.define("c", 100, depends_on="p")
        errs = []

        def writer():
            for i in range(300):
                s.define("p", 100 if i % 2 else 0, allow=["a"])
                s.load(s.snapshot())

        def reader():
            for _ in range(600):
                try:
                    s.evaluate("c", "a"); s.snapshot()
                except Exception as e:  # pragma: no cover
                    errs.append(e)
                if not s.evaluate("c", "a"):
                    errs.append("allow user lost")  # p always has allow=a, c rollout 100
        ts = [threading.Thread(target=writer)] + [threading.Thread(target=reader) for _ in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(errs, [])


if __name__ == "__main__":
    unittest.main()
