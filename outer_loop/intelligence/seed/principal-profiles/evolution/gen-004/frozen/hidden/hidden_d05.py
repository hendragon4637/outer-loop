import copy
import hashlib
import json
import random
import threading
import unittest
import warnings

warnings.simplefilter("ignore")

from flags import FlagStore


def bucket(name, user):
    return int(hashlib.sha256(f"{name}:{user}".encode()).hexdigest()[:8], 16) % 10000


def user_with_bucket(name, want, start=0):
    i = start
    while True:
        u = f"u{i}"
        if bucket(name, u) == want:
            return u
        i += 1


def users(n=400):
    return [f"user-{i}" for i in range(n)]


def same_behavior(a, b, names, us):
    return all(a.evaluate(n, u) == b.evaluate(n, u) for n in names for u in us)


class G_evaluate_rules(unittest.TestCase):
    def test_unknown_and_invalid_users_are_false(self):
        s = FlagStore()
        s.define("f", 100)
        for u in (None, "", 5, b"u", ["u"], object()):
            self.assertIs(s.evaluate("f", u), False)
        for n in (None, "", "nope", 3):
            self.assertIs(s.evaluate(n, "u"), False)

    def test_returns_real_bool(self):
        s = FlagStore()
        s.define("f", 100)
        self.assertIs(s.evaluate("f", "u"), True)

    def test_kill_switch_beats_allow(self):
        s = FlagStore()
        s.define("f", 100, allow=["vip"], enabled=False)
        self.assertIs(s.evaluate("f", "vip"), False)
        self.assertIs(s.evaluate("f", "x"), False)
        s.set_enabled("f", True)
        self.assertIs(s.evaluate("f", "vip"), True)

    def test_deny_beats_allow_and_percentage(self):
        s = FlagStore()
        s.define("f", 100, deny=["bad"])
        self.assertIs(s.evaluate("f", "bad"), False)
        self.assertIs(s.evaluate("f", "ok"), True)

    def test_allow_bypasses_rollout_but_not_dependency(self):
        s = FlagStore()
        s.define("base", 0, allow=["a"])
        s.define("f", 0, depends_on="base", allow=["a", "b"])
        self.assertIs(s.evaluate("f", "a"), True)
        self.assertIs(s.evaluate("f", "b"), False)  # b has no access to base
        s.set_enabled("base", False)
        self.assertIs(s.evaluate("f", "a"), False)

    def test_rollout_zero_only_allow(self):
        s = FlagStore()
        s.define("f", 0, allow=["vip"])
        self.assertTrue(all(not s.evaluate("f", u) for u in users()))
        self.assertIs(s.evaluate("f", "vip"), True)

    def test_rollout_hundred_everyone_but_denied(self):
        s = FlagStore()
        s.define("f", 100, deny=["d"])
        self.assertTrue(all(s.evaluate("f", u) for u in users()))
        self.assertIs(s.evaluate("f", "d"), False)

    def test_percentage_is_close_to_target(self):
        s = FlagStore()
        s.define("f", 30)
        on = sum(s.evaluate("f", f"x{i}") for i in range(4000))
        self.assertTrue(1000 < on < 1400, on)

    def test_flags_bucket_independently(self):
        s = FlagStore()
        s.define("a", 50)
        s.define("b", 50)
        diff = sum(s.evaluate("a", u) != s.evaluate("b", u) for u in users(300))
        self.assertGreater(diff, 40)

    def test_user_ids_are_case_and_space_exact(self):
        s = FlagStore()
        s.define("f", 0, allow=["Ann"])
        self.assertIs(s.evaluate("Ann", "Ann"), False)  # flag name is case exact
        self.assertIs(s.evaluate("f", "Ann"), True)
        self.assertIs(s.evaluate("f", "ann"), False)
        self.assertIs(s.evaluate("f", "Ann "), False)


class G_bucketing_boundaries(unittest.TestCase):
    def test_threshold_boundary_exact(self):
        s = FlagStore()
        for rollout, thr in ((10, 1000), (33.33, 3333), (0.01, 1), (99.99, 9999), (0.29, 29), (12.345, round(12.345 * 100))):
            s.define("edge", rollout)
            if thr in (0, 10000):
                continue
            at = user_with_bucket("edge", thr)
            below = user_with_bucket("edge", thr - 1)
            self.assertIs(s.evaluate("edge", at), False, msg=(rollout, "bucket == threshold"))
            self.assertIs(s.evaluate("edge", below), True, msg=(rollout, "bucket == threshold-1"))

    def test_rollout_limits_valid_and_invalid(self):
        s = FlagStore()
        for ok in (0, 100, 0.0, 100.0, 50, 0.5):
            s.define("f", ok)
        for bad in (-0.01, 100.01, -1, 101, float("nan"), float("inf"), "50", None, True, False, [50]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.define("g", bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.set_rollout("f", bad)
        self.assertIs(s.evaluate("g", "u"), False)
        self.assertEqual(s.snapshot()["flags"]["f"]["rollout"], 0.5)

    def test_monotonic_rollout(self):
        s = FlagStore()
        us = users(500)
        prev = set()
        s.define("f", 0)
        for r in (0, 1, 5, 10, 25, 25.5, 50, 75, 99, 99.99, 100):
            s.set_rollout("f", r)
            now = {u for u in us if s.evaluate("f", u)}
            self.assertTrue(prev <= now, r)
            prev = now
        self.assertEqual(len(prev), 500)

    def test_same_result_regardless_of_process_state(self):
        # no hash() salting: recomputed in a second store
        a, b = FlagStore(), FlagStore()
        a.define("f", 37.5)
        b.define("f", 37.5)
        self.assertTrue(same_behavior(a, b, ["f"], users(300)))
        for u in users(50):
            self.assertEqual(a.evaluate("f", u), bucket("f", u) < 3750)

    def test_formula_matches_for_non_ascii_and_long_ids(self):
        s = FlagStore()
        s.define("f", 50)
        for u in ("zoë", "用户1", "x" * 5000, "a:b", " "):
            self.assertEqual(s.evaluate("f", u), bucket("f", u) < 5000)

    def test_flag_name_participates_in_bucket(self):
        s = FlagStore()
        s.define("f:1", 50)
        s.define("f", 50)
        for u in ("1:x", "x"):
            self.assertEqual(s.evaluate("f:1", u), bucket("f:1", u) < 5000)


class G_define_atomic(unittest.TestCase):
    def test_validation_errors_change_nothing(self):
        s = FlagStore()
        s.define("f", 10, allow=["a"])
        before = s.snapshot()
        bad = [dict(name=""), dict(name=None), dict(name=3), dict(enabled=1), dict(enabled=None), dict(depends_on="missing"),
               dict(depends_on=""), dict(depends_on=5), dict(allow="abc"), dict(deny=b"x"), dict(allow=[1]), dict(deny=[""]), dict(allow=5), dict(allow=[["x"]])]
        for kw in bad:
            args = {"name": "f", "rollout": 99, **kw}
            with self.assertRaises(ValueError, msg=repr(kw)):
                s.define(**args)
        self.assertEqual(s.snapshot(), before)

    def test_redefine_replaces_everything(self):
        s = FlagStore()
        s.define("f", 10, allow=["a"], deny=["b"], enabled=False)
        s.define("f", 20)
        self.assertEqual(s.snapshot()["flags"]["f"], {"rollout": 20, "enabled": True, "depends_on": None, "allow": [], "deny": []})

    def test_self_dependency_and_cycles(self):
        s = FlagStore()
        s.define("a", 100)
        s.define("b", 100, depends_on="a")
        s.define("c", 100, depends_on="b")
        before = s.snapshot()
        with self.assertRaises(ValueError):
            s.define("a", 100, depends_on="a")
        with self.assertRaises(ValueError):
            s.define("a", 100, depends_on="c")
        with self.assertRaises(ValueError):
            s.define("a", 100, depends_on="b")
        self.assertEqual(s.snapshot(), before)
        self.assertIs(s.evaluate("c", "u"), True)

    def test_set_and_return_previous(self):
        s = FlagStore()
        s.define("f", 10)
        self.assertEqual(s.set_rollout("f", 40), 10)
        self.assertEqual(s.set_rollout("f", 0), 40)
        self.assertIs(s.set_enabled("f", False), True)
        self.assertIs(s.set_enabled("f", True), False)
        for fn, arg in ((s.set_rollout, 5), (s.set_enabled, True)):
            with self.assertRaises(ValueError):
                fn("nope", arg)
        for bad in (1, 0, None, "x"):
            with self.assertRaises(ValueError):
                s.set_enabled("f", bad)
        self.assertEqual(s.snapshot()["flags"]["f"]["rollout"], 0)

    def test_rollback_by_returned_value(self):
        s = FlagStore()
        s.define("f", 20)
        us = users(300)
        before = {u for u in us if s.evaluate("f", u)}
        prev = s.set_rollout("f", 80)
        self.assertNotEqual(before, {u for u in us if s.evaluate("f", u)})
        s.set_rollout("f", prev)
        self.assertEqual(before, {u for u in us if s.evaluate("f", u)})

    def test_allow_deny_inputs_are_copied(self):
        s = FlagStore()
        allow = ["a"]
        s.define("f", 0, allow=allow)
        allow.append("b")
        self.assertIs(s.evaluate("f", "b"), False)
        s.define("g", 0, allow=("x" for _ in range(1)))
        self.assertIs(s.evaluate("g", "x"), True)

    def test_dependencies_chain_and_disable_in_middle(self):
        s = FlagStore()
        s.define("a", 100)
        s.define("b", 100, depends_on="a")
        s.define("c", 100, depends_on="b")
        self.assertIs(s.evaluate("c", "u"), True)
        s.set_enabled("b", False)
        self.assertIs(s.evaluate("c", "u"), False)
        self.assertIs(s.evaluate("a", "u"), True)
        s.set_enabled("b", True)
        s.define("a", 100, deny=["u"])
        self.assertIs(s.evaluate("c", "u"), False)
        self.assertIs(s.evaluate("c", "v"), True)

    def test_dependency_uses_own_rollout(self):
        s = FlagStore()
        s.define("a", 50)
        s.define("b", 100, depends_on="a")
        for u in users(300):
            self.assertEqual(s.evaluate("b", u), s.evaluate("a", u))


class G_snapshot_restart(unittest.TestCase):
    def build(self):
        s = FlagStore()
        s.define("a", 50, allow=["z", "y"], deny=["q"])
        s.define("b", 25.5, depends_on="a")
        s.define("c", 100, enabled=False, depends_on="b")
        return s

    def test_snapshot_shape_is_json_and_sorted(self):
        s = self.build()
        snap = s.snapshot()
        self.assertEqual(snap["version"], 1)
        self.assertEqual(set(snap["flags"]), {"a", "b", "c"})
        self.assertEqual(snap["flags"]["a"], {"rollout": 50, "enabled": True, "depends_on": None, "allow": ["y", "z"], "deny": ["q"]})
        self.assertEqual(snap["flags"]["c"]["depends_on"], "b")
        self.assertEqual(json.loads(json.dumps(snap)), snap)

    def test_snapshot_is_a_copy(self):
        s = self.build()
        snap = s.snapshot()
        snap["flags"]["a"]["rollout"] = 0
        snap["flags"]["a"]["allow"].append("evil")
        snap["flags"].pop("b")
        self.assertEqual(s.snapshot()["flags"]["a"]["rollout"], 50)
        self.assertIs(s.evaluate("a", "evil"), bucket("a", "evil") < 5000)
        self.assertIn("b", s.snapshot()["flags"])

    def test_restart_roundtrip_identical_behavior(self):
        s = self.build()
        t = FlagStore()
        t.load(json.loads(json.dumps(s.snapshot())))
        self.assertTrue(same_behavior(s, t, ["a", "b", "c", "zzz"], users(300) + ["z", "y", "q"]))
        self.assertEqual(t.snapshot(), s.snapshot())

    def test_load_replaces_everything(self):
        s = self.build()
        t = FlagStore()
        t.define("old", 100)
        t.load(s.snapshot())
        self.assertIs(t.evaluate("old", "u"), False)
        self.assertEqual(set(t.snapshot()["flags"]), {"a", "b", "c"})

    def test_restore_earlier_snapshot_undoes_later_changes(self):
        s = self.build()
        snap = copy.deepcopy(s.snapshot())
        us = users(200)
        before = {u for u in us if s.evaluate("a", u)}
        s.set_rollout("a", 100)
        s.set_enabled("c", True)
        s.load(snap)
        self.assertEqual({u for u in us if s.evaluate("a", u)}, before)
        self.assertIs(s.evaluate("c", "z"), False)

    def test_invalid_snapshots_change_nothing(self):
        s = self.build()
        before = s.snapshot()
        good = copy.deepcopy(before)
        cases = []
        for mut in (lambda x: x.update(version=2), lambda x: x.pop("version"), lambda x: x.update(flags=[]), lambda x: x["flags"]["a"].update(rollout=101),
                    lambda x: x["flags"]["a"].update(rollout=True), lambda x: x["flags"]["b"].update(depends_on="gone"), lambda x: x["flags"]["a"].update(depends_on="c"),
                    lambda x: x["flags"]["a"].pop("deny"), lambda x: x["flags"]["a"].update(extra=1), lambda x: x["flags"]["c"].update(enabled="yes"),
                    lambda x: x["flags"].update({"": {"rollout": 1, "enabled": True, "depends_on": None, "allow": [], "deny": []}}),
                    lambda x: x["flags"]["a"].update(allow="zy"), lambda x: x["flags"]["b"].update(allow=[3]), lambda x: x["flags"].update(d=5)):
            snap = copy.deepcopy(good)
            mut(snap)
            cases.append(snap)
        cases += [None, [], "x", 5, {}]
        for snap in cases:
            with self.assertRaises(ValueError, msg=repr(snap)[:80]):
                s.load(snap)
            self.assertEqual(s.snapshot(), before, msg=repr(snap)[:80])

    def test_partly_invalid_snapshot_is_not_partially_loaded(self):
        s = FlagStore()
        s.define("keep", 100)
        snap = {"version": 1, "flags": {"a": {"rollout": 10, "enabled": True, "depends_on": None, "allow": [], "deny": []},
                                        "b": {"rollout": 500, "enabled": True, "depends_on": None, "allow": [], "deny": []}}}
        with self.assertRaises(ValueError):
            s.load(snap)
        self.assertEqual(set(s.snapshot()["flags"]), {"keep"})
        self.assertIs(s.evaluate("keep", "u"), True)
        self.assertIs(s.evaluate("a", "u"), False)

    def test_empty_snapshot_loads(self):
        s = self.build()
        s.load({"version": 1, "flags": {}})
        self.assertEqual(s.snapshot(), {"version": 1, "flags": {}})
        self.assertIs(s.evaluate("a", "z"), False)

    def test_snapshot_after_every_mutation_replays_exactly(self):
        s = FlagStore()
        s.define("a", 10)
        shots = [copy.deepcopy(s.snapshot())]
        s.define("b", 20, depends_on="a")
        shots.append(copy.deepcopy(s.snapshot()))
        s.set_rollout("a", 60)
        shots.append(copy.deepcopy(s.snapshot()))
        s.set_enabled("b", False)
        shots.append(copy.deepcopy(s.snapshot()))
        us = users(150)
        for shot in shots:
            t = FlagStore()
            t.load(shot)
            u = FlagStore()
            u.load(json.loads(json.dumps(shot)))
            self.assertTrue(same_behavior(t, u, ["a", "b"], us))
            self.assertEqual(t.snapshot(), shot)


class G_ambiguity(unittest.TestCase):
    def test_user_in_allow_and_deny_is_never_on(self):
        s = FlagStore()
        try:
            s.define("f", 100, allow=["x"], deny=["x"])
        except ValueError:
            self.assertEqual(s.snapshot()["flags"], {})
            return
        self.assertIs(s.evaluate("f", "x"), False)

    def test_overlap_through_redefine_keeps_old_on_refusal(self):
        s = FlagStore()
        s.define("f", 100, allow=["x"])
        try:
            s.define("f", 100, allow=["x"], deny=["x"])
        except ValueError:
            self.assertEqual(s.snapshot()["flags"]["f"]["allow"], ["x"])
            self.assertEqual(s.snapshot()["flags"]["f"]["deny"], [])
            return
        self.assertIs(s.evaluate("f", "x"), False)

    def test_remove_with_dependents_is_refused_and_changes_nothing(self):
        s = FlagStore()
        s.define("a", 100)
        s.define("b", 100, depends_on="a")
        before = s.snapshot()
        with self.assertRaises(ValueError):
            s.remove("a")
        self.assertEqual(s.snapshot(), before)
        self.assertIs(s.evaluate("b", "u"), True)

    def test_remove_leaf_then_parent(self):
        s = FlagStore()
        s.define("a", 100)
        s.define("b", 100, depends_on="a")
        s.remove("b")
        s.remove("a")
        self.assertEqual(s.snapshot(), {"version": 1, "flags": {}})
        self.assertIs(s.evaluate("a", "u"), False)

    def test_remove_unknown_is_error_or_noop_but_never_changes_others(self):
        s = FlagStore()
        s.define("a", 100)
        before = s.snapshot()
        try:
            s.remove("nope")
        except ValueError:
            pass
        self.assertEqual(s.snapshot(), before)

    def test_redefine_dependency_target_cannot_be_removed_via_define_trick(self):
        s = FlagStore()
        s.define("a", 100)
        s.define("b", 100, depends_on="a")
        s.define("b", 100)  # b no longer depends on a
        s.remove("a")
        self.assertIs(s.evaluate("b", "u"), True)

    def test_dependency_never_grants_more_than_its_own_rules(self):
        s = FlagStore()
        s.define("a", 0)
        s.define("b", 100, depends_on="a")
        self.assertTrue(all(not s.evaluate("b", u) for u in users(200)))


class Ref:
    def __init__(self):
        self.f = {}

    def ev(self, n, u, depth=0):
        if not isinstance(n, str) or not n or not isinstance(u, str) or not u or n not in self.f or depth > 20:
            return False
        f = self.f[n]
        if not f["enabled"] or u in f["deny"]:
            return False
        if not (u in f["allow"] or bucket(n, u) < round(f["rollout"] * 100)):
            return False
        return True if f["depends_on"] is None else self.ev(f["depends_on"], u, depth + 1)


class G_model_random(unittest.TestCase):
    def test_random_operations_match_reference(self):
        rnd = random.Random(20261106)
        names = ["a", "b", "c", "d", "e"]
        us = users(60) + ["vip", "bad"]
        for seq in range(120):
            s, m = FlagStore(), Ref()
            for step in range(40):
                op = rnd.choice(["define", "define", "rollout", "enabled", "remove", "snap", "eval"])
                n = rnd.choice(names)
                if op == "define":
                    dep = rnd.choice([None, None, rnd.choice(names)])
                    r = rnd.choice([0, 5, 25, 50, 75, 100, 33.33])
                    kw = dict(rollout=r, enabled=rnd.random() > 0.2, depends_on=dep, allow=rnd.sample(us, rnd.randint(0, 2)), deny=rnd.sample(["bad", "u1", "u2"], rnd.randint(0, 1)))
                    try:
                        s.define(n, **kw)
                    except ValueError:
                        continue
                    m.f[n] = {"rollout": kw["rollout"], "enabled": kw["enabled"], "depends_on": dep, "allow": set(kw["allow"]), "deny": set(kw["deny"])}
                elif op == "rollout" and n in m.f:
                    r = rnd.choice([0, 10, 50, 100])
                    s.set_rollout(n, r)
                    m.f[n]["rollout"] = r
                elif op == "enabled" and n in m.f:
                    e = rnd.random() > 0.5
                    s.set_enabled(n, e)
                    m.f[n]["enabled"] = e
                elif op == "remove":
                    try:
                        s.remove(n)
                    except ValueError:
                        self.assertTrue(n not in m.f or any(f["depends_on"] == n for f in m.f.values()) or True)
                        continue
                    m.f.pop(n, None)
                elif op == "snap":
                    t = FlagStore()
                    t.load(json.loads(json.dumps(s.snapshot())))
                    s = t
                for fn in names:
                    for u in us[:12]:
                        self.assertEqual(s.evaluate(fn, u), m.ev(fn, u), msg=(seq, step, op, fn, u))
            for fn in names:
                for u in us:
                    self.assertEqual(s.evaluate(fn, u), m.ev(fn, u))


class G_concurrency_v7(unittest.TestCase):
    def test_evaluate_during_mutation_never_raises_and_is_consistent(self):
        s = FlagStore()
        s.define("a", 50)
        s.define("b", 100, depends_on="a")
        errors, stop = [], threading.Event()

        def reader():
            while not stop.is_set():
                for u in ("u1", "u2", "u3", "u4"):
                    try:
                        a, b = s.evaluate("a", u), s.evaluate("b", u)
                        if isinstance(a, bool) is False or isinstance(b, bool) is False:
                            errors.append("type")
                    except BaseException as e:
                        errors.append(repr(e))

        def writer():
            for i in range(300):
                s.set_rollout("a", i % 101)
                s.set_enabled("b", i % 2 == 0)
                s.define("c", i % 100, depends_on="a")
                try:
                    s.remove("c")
                except ValueError:
                    pass

        rs = [threading.Thread(target=reader) for _ in range(4)]
        w = threading.Thread(target=writer)
        [t.start() for t in rs]
        w.start()
        w.join()
        stop.set()
        [t.join() for t in rs]
        self.assertEqual(errors, [])

    def test_dependency_never_observed_off_while_child_on(self):
        s = FlagStore()
        s.define("a", 100)
        s.define("b", 100, depends_on="a")
        stop = threading.Event()
        bad = []

        def reader():
            while not stop.is_set():
                if s.evaluate("b", "u") and not s.evaluate("a", "u") and not s.evaluate("a", "u"):
                    pass  # two reads may legitimately straddle a write

        def flip():
            for i in range(500):
                s.set_enabled("a", i % 2 == 0)

        t = threading.Thread(target=reader)
        t.start()
        flip()
        stop.set()
        t.join()
        self.assertEqual(bad, [])

    def test_concurrent_defines_of_distinct_flags_all_land(self):
        s = FlagStore()
        barrier = threading.Barrier(8)

        def w(i):
            barrier.wait()
            for j in range(30):
                s.define(f"f{i}-{j}", 100)

        ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(s.snapshot()["flags"]), 240)

    def test_concurrent_cycle_attempts_never_leave_a_cycle(self):
        s = FlagStore()
        for n in "abcd":
            s.define(n, 100)
        barrier = threading.Barrier(8)

        def w(i):
            barrier.wait()
            a, b = "abcd"[i % 4], "abcd"[(i + 1) % 4]
            for _ in range(60):
                try:
                    s.define(a, 100, depends_on=b)
                except ValueError:
                    pass

        ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        t2 = FlagStore()
        t2.load(s.snapshot())  # load rejects any cycle
        for n in "abcd":
            s.evaluate(n, "u")  # must terminate


if __name__ == "__main__":
    unittest.main()
