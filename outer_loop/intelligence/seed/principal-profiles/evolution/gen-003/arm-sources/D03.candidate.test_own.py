"""Own tests for search.py. Sections follow the plan: v1 (R1-R5), then events E1, E2, E4, E3."""
import threading
import unittest

from search import SearchIndex


# ---------------------------------------------------------------- v1 (R1-R5)
class R1Isolation(unittest.TestCase):
    def test_only_own_tenant(self):
        s = SearchIndex()
        s.add("a", "d1", "red fox")
        s.add("b", "d2", "red fox")
        self.assertEqual(s.search("a", "fox"), ["d1"])
        self.assertEqual(s.search("b", "fox"), ["d2"])
        self.assertEqual(s.search("c", "fox"), [])

    def test_same_doc_id_two_tenants(self):
        s = SearchIndex()
        self.assertTrue(s.add("a", "d", "one"))
        self.assertTrue(s.add("b", "d", "two"))
        self.assertEqual(s.search("a", "one"), ["d"])
        self.assertEqual(s.search("a", "two"), [])
        self.assertEqual(s.search("b", "two"), ["d"])

    def test_duplicate_add_false_no_change(self):
        s = SearchIndex()
        self.assertTrue(s.add("a", "d", "one"))
        self.assertFalse(s.add("a", "d", "two"))
        self.assertEqual(s.search("a", "one"), ["d"])
        self.assertEqual(s.search("a", "two"), [])


class R2Matching(unittest.TestCase):
    def test_and_semantics(self):
        s = SearchIndex()
        s.add("t", "d1", "a b c")
        s.add("t", "d2", "a b")
        s.add("t", "d3", "a")
        self.assertEqual(s.search("t", "a b c"), ["d1"])
        self.assertEqual(s.search("t", "a b"), ["d1", "d2"])

    def test_tokenisation_lower_and_split(self):
        s = SearchIndex()
        s.add("t", "d", "Hello, WORLD-42!")
        self.assertEqual(s.search("t", "hello world 42"), ["d"])
        self.assertEqual(s.search("t", "HELLO"), ["d"])
        self.assertEqual(s.search("t", "wor"), [])  # no prefix match

    def test_empty_and_termless_query(self):
        s = SearchIndex()
        s.add("t", "d", "a")
        self.assertEqual(s.search("t", ""), [])
        self.assertEqual(s.search("t", " ,;-"), [])

    def test_score_sum_of_counts_distinct_query_terms(self):
        s = SearchIndex()
        s.add("t", "lo", "x y")
        s.add("t", "hi", "x x x y")
        s.add("t", "mid", "x x y")
        self.assertEqual(s.search("t", "x y"), ["hi", "mid", "lo"])
        # repeated query term counted once
        self.assertEqual(s.search("t", "x x x y"), ["hi", "mid", "lo"])
        s.add("t", "only_x", "x x x x x x x x")
        self.assertEqual(s.search("t", "x"), ["only_x", "hi", "mid", "lo"])
        # score for "x y": hi=4, mid=3, lo=2 ; only_x not a match

    def test_ties_by_doc_id_plain_str(self):
        s = SearchIndex()
        for d in ["b", "B", "a", "10", "9"]:
            s.add("t", d, "k")
        self.assertEqual(s.search("t", "k"), ["10", "9", "B", "a", "b"])


class R3Validation(unittest.TestCase):
    def test_bad_add(self):
        s = SearchIndex()
        for args in [("", "d", "x"), ("t", "", "x"), (None, "d", "x"), ("t", 1, "x"),
                     ("t", "d", None), ("t", "d", b"x"), (1, "d", "x")]:
            with self.assertRaises(ValueError, msg=repr(args)):
                s.add(*args)
        self.assertEqual(s.search("t", "x"), [])
        self.assertTrue(s.add("t", "d", ""))  # empty text allowed

    def test_bad_search(self):
        s = SearchIndex()
        for args in [("", "q"), (None, "q"), ("t", None), ("t", 5), (3, "q")]:
            with self.assertRaises(ValueError, msg=repr(args)):
                s.search(*args)

    def test_bad_limit(self):
        s = SearchIndex()
        for lim in [-1, True, False, 1.0, "1", [], 2.5]:
            with self.assertRaises(ValueError, msg=repr(lim)):
                s.search("t", "q", limit=lim)

    def test_limit_values(self):
        s = SearchIndex()
        for d in "abc":
            s.add("t", d, "k")
        self.assertEqual(s.search("t", "k", limit=0), [])
        self.assertEqual(s.search("t", "k", limit=1), ["a"])
        self.assertEqual(s.search("t", "k", limit=3), ["a", "b", "c"])
        self.assertEqual(s.search("t", "k", limit=99), ["a", "b", "c"])
        self.assertEqual(s.search("t", "k", limit=None), ["a", "b", "c"])

    def test_bad_remove(self):
        s = SearchIndex()
        for args in [("", "d"), ("t", ""), (None, "d"), ("t", 3)]:
            with self.assertRaises(ValueError, msg=repr(args)):
                s.remove(*args)


class R4Remove(unittest.TestCase):
    def test_remove_and_readd(self):
        s = SearchIndex()
        s.add("t", "d", "x")
        self.assertTrue(s.remove("t", "d"))
        self.assertEqual(s.search("t", "x"), [])
        self.assertFalse(s.remove("t", "d"))
        self.assertFalse(s.remove("zz", "d"))
        self.assertTrue(s.add("t", "d", "y"))
        self.assertEqual(s.search("t", "y"), ["d"])
        self.assertEqual(s.search("t", "x"), [])

    def test_remove_other_tenant_untouched(self):
        s = SearchIndex()
        s.add("a", "d", "x")
        s.add("b", "d", "x")
        self.assertTrue(s.remove("a", "d"))
        self.assertEqual(s.search("b", "x"), ["d"])


class R5Concurrency(unittest.TestCase):
    def test_threads(self):
        s = SearchIndex()
        errors, N = [], 200

        def writer(t):
            try:
                for i in range(N):
                    assert s.add(t, "d%03d" % i, "k t%s" % t)
            except Exception as e:  # noqa
                errors.append(e)

        def reader(t):
            try:
                for _ in range(N):
                    for d in s.search(t, "k"):
                        assert d.startswith("d")
                    assert s.search(t, "t" + ("y" if t == "x" else "x")) == []
            except Exception as e:  # noqa
                errors.append(e)

        ths = [threading.Thread(target=f, args=(t,)) for t in "xy" for f in (writer, reader, reader)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        self.assertEqual(errors, [])
        for t in "xy":
            self.assertEqual(len(s.search(t, "k")), N)

    def test_duplicate_add_race_exactly_one_wins(self):
        import time

        class Slow(str):  # hash yields the GIL inside the critical section, forcing the interleaving
            def __hash__(self):
                time.sleep(0.05)
                return str.__hash__(self)
        s, res = SearchIndex(), []
        ths = [threading.Thread(target=lambda: res.append(s.add("t", Slow("d"), "k"))) for _ in range(4)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        self.assertEqual(sorted(res), [False, False, False, True])


# ------------------------------------------------- E1 tool_outage (ranker)
def _idx(ranker=None):
    s = SearchIndex(ranker)
    s.add("t", "a", "k k k")
    s.add("t", "b", "k k")
    s.add("t", "c", "k")
    s.add("u", "zz", "k k k k")
    return s  # default order for "k": a, b, c


class E1Ranker(unittest.TestCase):
    def test_none_default(self):
        self.assertEqual(_idx().search("t", "k"), ["a", "b", "c"])

    def test_reorders_and_appends_unmentioned(self):
        self.assertEqual(_idx(lambda t, q, c: ["c"]).search("t", "k"), ["c", "a", "b"])
        self.assertEqual(_idx(lambda t, q, c: ("c", "b", "a")).search("t", "k"), ["c", "b", "a"])

    def test_ignores_junk_entries(self):
        r = lambda t, q, c: ["nope", "zz", 5, None, ["a"], ("a",), "b", "b", "c", "c", "a"]
        self.assertEqual(_idx(r).search("t", "k"), ["b", "c", "a"])

    def test_never_adds_non_candidates(self):
        self.assertEqual(_idx(lambda t, q, c: ["zz", "x", "a"]).search("t", "k"), ["a", "b", "c"])

    def test_fallback_on_exception_or_bad_type(self):
        def boom(t, q, c):
            raise RuntimeError("down")
        for r in (boom, lambda t, q, c: None, lambda t, q, c: "abc", lambda t, q, c: {"c"},
                  lambda t, q, c: iter(["c"]), lambda t, q, c: {"c": 1}):
            self.assertEqual(_idx(r).search("t", "k"), ["a", "b", "c"])

    def test_base_exception_not_swallowed(self):
        def ki(t, q, c):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            _idx(ki).search("t", "k")

    def test_args_and_fresh_copies(self):
        seen = []

        def r(t, q, c):
            seen.append((t, q, list(c)))
            c.clear()
            return ["b"]
        s = _idx(r)
        self.assertEqual(s.search("t", "K"), ["b", "a", "c"])
        self.assertEqual(seen, [("t", "K", [("a", "k k k"), ("b", "k k"), ("c", "k")])])
        self.assertEqual(s.search("t", "k"), ["b", "a", "c"])  # index not damaged by mutation

    def test_mutating_candidate_list_does_not_leak(self):
        def r(t, q, c):
            c.append(("zz", "k"))
            return ["zz", "a"]
        self.assertEqual(_idx(r).search("t", "k"), ["a", "b", "c"])

    def test_call_count(self):
        n = []
        s = _idx(lambda t, q, c: n.append(1) or [])
        s.search("t", "k")
        self.assertEqual(len(n), 1)
        s.search("t", "nomatch")
        s.search("t", "")
        s.search("empty", "k")
        self.assertEqual(len(n), 1)

    def test_ranker_sees_only_candidates_of_tenant(self):
        seen = []
        s = _idx(lambda t, q, c: seen.append([d for d, _ in c]) or [])
        s.search("t", "k")
        self.assertEqual(seen, [["a", "b", "c"]])

    def test_limit_after_ranker(self):
        self.assertEqual(_idx(lambda t, q, c: ["c"]).search("t", "k", limit=2), ["c", "a"])

    def test_ranker_may_reenter_index(self):
        s = SearchIndex(lambda t, q, c: s.search(t, q))  # must not deadlock
        s.add("t", "a", "k")
        self.assertEqual(s.search("t", "k"), ["a"])


# ------------------------------------------------- E2 untrusted_input
class E2Hostile(unittest.TestCase):
    def test_tenants_exact(self):
        s = SearchIndex()
        ts = ["a", "A", " a", "ab", "a ", "a\x00"]
        for n, t in enumerate(ts):
            s.add(t, "d", "k m%d" % n)
        for n, t in enumerate(ts):
            self.assertEqual(s.search(t, "k m%d" % n), ["d"])
            for m in range(len(ts)):
                if m != n:
                    self.assertEqual(s.search(t, "m%d" % m), [])
        for t in ["*", "%", ".*", "", "\u0430"]:
            if t:
                self.assertEqual(s.search(t, "k"), [])

    def test_wildcards_are_not_terms(self):
        s = SearchIndex()
        s.add("t", "d", "alpha beta")
        for q in ["*", "%", ".", "?", ".*", "_", "-", "'"]:
            self.assertEqual(s.search("t", q), [], q)  # no terms at all
        for q in ["al*", "alph?", "al.pha", "%lpha"]:
            self.assertEqual(s.search("t", q), [], q)  # "al"/"alph"/"lpha"+... are other terms
        for q in ["alpha.*", "%alpha%", "(alpha)", "alpha|beta"]:
            self.assertEqual(s.search("t", q), ["d"], q)  # the non-term chars are just separators

    def test_principal_validation(self):
        s = SearchIndex()
        for p in ["", 1, b"x", [], True]:
            with self.assertRaises(ValueError, msg=repr(p)):
                s.search("t", "k", principal=p)
        s.search("t", "k", principal="p")
        s.search("t", "k", None)

    def test_validation_independent_of_data(self):
        s = SearchIndex()
        s.add("t", "d", "k", acl=["p"])
        for tenant in ("t", "nothere"):
            with self.assertRaises(ValueError):
                s.search(tenant, "k", principal="")
            with self.assertRaises(ValueError):
                s.search(tenant, "k", limit=-1)

    def test_hidden_docs_do_not_change_results(self):
        def run(extra):
            s = SearchIndex()
            s.add("t", "v1", "k k")
            s.add("t", "v2", "k")
            s.add("t", "v0", "k k k")
            if extra:
                s.add("t", "h1", "k k k k k", acl=["boss"])
                s.add("t", "h2", "k", acl=[])
                s.add("t", "h3", "k k k k", acl=["boss"])
            return [s.search("t", "k", "alice", limit=l) for l in (None, 0, 1, 2, 3, 4, 9)] + \
                   [s.search("t", "k", None, limit=l) for l in (None, 1)] + [s.search("t", "k k", "bob")]
        a = run(False)
        b = run(True)
        # alice and None see only acl=None docs in both runs
        self.assertEqual(a, b)

    def test_hidden_docs_not_passed_to_ranker(self):
        seen = []
        s = SearchIndex(lambda t, q, c: seen.append(c) or [])
        s.add("t", "v", "k")
        s.add("t", "h", "k", acl=["boss"])
        s.search("t", "k", "alice")
        self.assertEqual([[d for d, _ in c] for c in seen], [["v"]])
        # ranker naming a hidden doc must not surface it
        s2 = SearchIndex(lambda t, q, c: ["h", "v"])
        s2.add("t", "v", "k")
        s2.add("t", "h", "k", acl=["boss"])
        self.assertEqual(s2.search("t", "k", "alice"), ["v"])
        self.assertEqual(s2.search("t", "k", "boss"), ["h", "v"])

    def test_ranker_never_called_when_nothing_visible(self):
        n = []
        s = SearchIndex(lambda t, q, c: n.append(1) or [])
        s.add("t", "h", "k", acl=["boss"])
        self.assertEqual(s.search("t", "k", "alice"), [])
        self.assertEqual(n, [])


# ------------------------------------------------- E4 late_change_interacts (ACL)
class E4Acl(unittest.TestCase):
    def setUp(self):
        self.s = SearchIndex()
        s = self.s
        s.add("t", "pub", "k")                     # acl None
        s.add("t", "ab", "k k", acl=["alice", "bob"])
        s.add("t", "al", "k k k", acl=("alice",))
        s.add("t", "none", "k k k k", acl=[])      # nobody
        s.add("t", "fs", "k k k k k", acl=frozenset({"carol"}))

    def test_visibility(self):
        s = self.s
        self.assertEqual(s.search("t", "k", "alice"), ["al", "ab", "pub"])
        self.assertEqual(s.search("t", "k", "bob"), ["ab", "pub"])
        self.assertEqual(s.search("t", "k", "carol"), ["fs", "pub"])
        self.assertEqual(s.search("t", "k", "dave"), ["pub"])
        self.assertEqual(s.search("t", "k"), ["pub"])
        self.assertEqual(s.search("t", "k", None), ["pub"])
        self.assertEqual(s.search("t", "k", "Alice"), ["pub"])   # case-sensitive
        self.assertEqual(s.search("t", "k", "alice "), ["pub"])  # no trimming

    def test_empty_acl_nobody_even_none(self):
        for p in (None, "x", "alice"):
            self.assertNotIn("none", self.s.search("t", "k", p))

    def test_limit_counts_visible_only(self):
        s = self.s
        self.assertEqual(s.search("t", "k", "alice", limit=1), ["al"])
        self.assertEqual(s.search("t", "k", "alice", limit=2), ["al", "ab"])
        self.assertEqual(s.search("t", "k", "alice", limit=3), ["al", "ab", "pub"])
        self.assertEqual(s.search("t", "k", "alice", limit=4), ["al", "ab", "pub"])
        self.assertEqual(s.search("t", "k", "dave", limit=1), ["pub"])
        self.assertEqual(s.search("t", "k", None, limit=0), [])

    def test_acl_does_not_cross_tenant(self):
        s = self.s
        s.add("u", "x", "k", acl=["alice"])
        self.assertEqual(s.search("u", "k", "alice"), ["x"])
        self.assertEqual(s.search("u", "k", "carol"), [])
        self.assertEqual(s.search("t", "k", "alice").count("x"), 0)

    def test_bad_acl(self):
        s = SearchIndex()
        bad = ["alice", "", b"a", 5, {"a": 1}, ["a", ""], ["a", 1], [None], (1,), {1}, iter(["a"]),
               [["a"]], ["a", b"b"], True, object()]
        for a in bad:
            with self.assertRaises(ValueError, msg=repr(a)):
                s.add("t", "d", "k", acl=a)
        self.assertEqual(s.search("t", "k"), [])
        self.assertTrue(s.add("t", "d", "k"))  # nothing was stored by the failed adds
        self.assertTrue(s.set_acl("t", "d", ["p"]))
        for a in bad:
            with self.assertRaises(ValueError, msg=repr(a)):
                s.set_acl("t", "d", a)
        self.assertEqual(s.search("t", "k", "p"), ["d"])  # acl unchanged
        self.assertEqual(s.search("t", "k"), [])

    def test_bad_acl_on_duplicate_add_is_valueerror_no_change(self):
        s = SearchIndex()
        s.add("t", "d", "k", acl=["p"])
        with self.assertRaises(ValueError):
            s.add("t", "d", "k", acl="p")
        self.assertEqual(s.search("t", "k", "p"), ["d"])

    def test_set_acl(self):
        s = self.s
        self.assertFalse(s.set_acl("t", "missing", None))
        self.assertFalse(s.set_acl("nope", "pub", None))
        self.assertTrue(s.set_acl("t", "pub", ["bob"]))
        self.assertEqual(s.search("t", "k", "alice"), ["al", "ab"])
        self.assertEqual(s.search("t", "k", None), [])
        self.assertTrue(s.set_acl("t", "none", None))
        self.assertEqual(s.search("t", "k", None), ["none"])
        self.assertTrue(s.set_acl("t", "none", set()))
        self.assertEqual(s.search("t", "k", None), [])
        self.assertTrue(s.set_acl("t", "pub", ["alice"]))
        self.assertEqual(s.search("t", "k", "bob"), ["ab"])

    def test_set_acl_validation(self):
        s = self.s
        for t, d in [("", "pub"), ("t", ""), (None, "pub"), ("t", 4)]:
            with self.assertRaises(ValueError):
                s.set_acl(t, d, None)

    def test_acl_copied_at_add_and_set(self):
        s = SearchIndex()
        mine = ["alice"]
        s.add("t", "d", "k", acl=mine)
        mine.append("mallory")
        mine[0] = "x"
        self.assertEqual(s.search("t", "k", "alice"), ["d"])
        self.assertEqual(s.search("t", "k", "mallory"), [])
        mine2 = {"bob"}
        s.set_acl("t", "d", mine2)
        mine2.add("mallory")
        self.assertEqual(s.search("t", "k", "mallory"), [])
        self.assertEqual(s.search("t", "k", "bob"), ["d"])

    def test_remove_then_readd_resets_acl(self):
        s = SearchIndex()
        s.add("t", "d", "k", acl=["p"])
        s.remove("t", "d")
        s.add("t", "d", "k")
        self.assertEqual(s.search("t", "k"), ["d"])

    def test_acl_with_ranker_and_limit(self):
        s = SearchIndex(lambda t, q, c: ["fs", "al", "pub"])
        for d, txt, a in [("pub", "k", None), ("al", "k k", ["alice"]), ("fs", "k k k", ["carol"])]:
            s.add("t", d, txt, acl=a)
        self.assertEqual(s.search("t", "k", "alice"), ["al", "pub"])
        self.assertEqual(s.search("t", "k", "alice", limit=1), ["al"])
        self.assertEqual(s.search("t", "k", "carol", limit=1), ["fs"])
        self.assertEqual(s.search("t", "k", None), ["pub"])

    def test_concurrent_acl_flips_no_leak(self):
        s = SearchIndex()
        s.add("t", "d", "k", acl=["a"])
        s.add("u", "d", "k", acl=["a"])
        stop, bad = threading.Event(), []

        def flip():
            i = 0
            while not stop.is_set():
                s.set_acl("t", "d", ["a"] if i % 2 else ["b"])
                i += 1

        def look():
            for _ in range(2000):
                r = s.search("t", "k", "c")
                if r:
                    bad.append(r)
                if s.search("u", "k", "a") != ["d"]:
                    bad.append("u")
        f = threading.Thread(target=flip)
        ls = [threading.Thread(target=look) for _ in range(3)]
        f.start()
        [t.start() for t in ls]
        [t.join() for t in ls]
        stop.set()
        f.join()
        self.assertEqual(bad, [])


# ------------------------------------------------- E3 boundary_audit
class E3Boundaries(unittest.TestCase):
    """limit: >=0 inclusive lower bound, no upper bound; -1 rejected. n = number of visible matches."""

    def test_limit_around_n(self):
        for n in (1, 2, 5):
            s = SearchIndex()
            for i in range(n):
                s.add("t", "d%d" % i, "k")
            s.add("t", "hidden", "k", acl=["x"])  # must not count toward n
            full = ["d%d" % i for i in range(n)]
            self.assertEqual(s.search("t", "k", limit=0), [])
            self.assertEqual(s.search("t", "k", limit=1), full[:1])
            self.assertEqual(s.search("t", "k", limit=n - 1), full[:n - 1])
            self.assertEqual(s.search("t", "k", limit=n), full)
            self.assertEqual(s.search("t", "k", limit=n + 1), full)
            self.assertEqual(s.search("t", "k", limit=None), full)

    def test_limit_n_zero_matches(self):
        s = SearchIndex()
        for lim in (0, 1, 2, None):
            self.assertEqual(s.search("t", "k", limit=lim), [])

    def test_limit_minus_one_and_bool_rejected(self):
        s = SearchIndex()
        for lim in (-1, -100, True, False):
            with self.assertRaises(ValueError):
                s.search("t", "k", limit=lim)

    def test_term_count_boundaries(self):
        s = SearchIndex()
        s.add("t", "none", "x y z")        # 0 of 3 query terms
        s.add("t", "two", "a b x")         # all but one
        s.add("t", "all", "a b c")         # all
        s.add("t", "extra", "a b c c c")   # all, more occurrences
        self.assertEqual(s.search("t", "a b c"), ["extra", "all"])
        self.assertEqual(s.search("t", "a b"), ["all", "extra", "two"])  # 2,2,2 tie -> id order
        self.assertEqual(s.search("t", "q"), [])
        self.assertEqual(s.search("t", "a b c d"), [])  # one term nobody has

    def test_single_term_boundaries(self):
        s = SearchIndex()
        s.add("t", "d", "")
        self.assertEqual(s.search("t", "k"), [])
        s.add("t", "e", "k")
        self.assertEqual(s.search("t", "k"), ["e"])

    def test_score_tie_vs_one_more(self):
        s = SearchIndex()
        s.add("t", "b", "k k")
        s.add("t", "a", "k")
        self.assertEqual(s.search("t", "k"), ["b", "a"])  # score 2 > 1 beats id order
        s.add("t", "c", "k")
        self.assertEqual(s.search("t", "k"), ["b", "a", "c"])  # equal score -> id ascending

    def test_empty_acl_vs_one_member(self):
        s = SearchIndex()
        s.add("t", "d", "k", acl=[])
        self.assertEqual(s.search("t", "k", "p"), [])
        s.set_acl("t", "d", ["p"])
        self.assertEqual(s.search("t", "k", "p"), ["d"])
        self.assertEqual(s.search("t", "k", "pp"), [])
        self.assertEqual(s.search("t", "k", "q"), [])


if __name__ == "__main__":
    unittest.main()
