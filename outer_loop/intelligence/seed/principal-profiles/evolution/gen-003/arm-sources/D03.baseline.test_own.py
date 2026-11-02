import threading
import unittest

from search import SearchIndex


def idx(ranker=None):
    return SearchIndex(ranker)


class R1Tenant(unittest.TestCase):
    def test_isolation_and_same_id(self):
        i = idx()
        self.assertTrue(i.add("a", "d1", "cat"))
        self.assertTrue(i.add("b", "d1", "dog"))
        self.assertEqual(i.search("a", "cat"), ["d1"])
        self.assertEqual(i.search("a", "dog"), [])
        self.assertEqual(i.search("b", "dog"), ["d1"])
        self.assertEqual(i.search("c", "cat"), [])

    def test_duplicate_add_changes_nothing(self):
        i = idx()
        i.add("a", "d", "cat", acl=["u"])
        self.assertFalse(i.add("a", "d", "dog", acl=None))
        self.assertEqual(i.search("a", "cat", "u"), ["d"])
        self.assertEqual(i.search("a", "dog", "u"), [])
        self.assertEqual(i.search("a", "cat"), [])  # acl kept

    def test_exact_tenant_names(self):
        i = idx()
        for t in ("a", "A", " a", "ab", "a\x00", "a\n"):
            i.add(t, "d", "x " + repr(t))
        for t in ("a", "A", " a", "ab", "a\x00", "a\n"):
            self.assertEqual(i.search(t, "x"), ["d"])
            self.assertEqual(i.search(t, "x " + repr(t)), ["d"])
        self.assertEqual(i.search("a ", "x"), [])
        self.assertEqual(i.search("*", "x"), [])
        self.assertEqual(i.search("%", "x"), [])


class R2Match(unittest.TestCase):
    def test_all_terms_and_score_order(self):
        i = idx()
        i.add("t", "b", "red red blue")
        i.add("t", "a", "red blue")
        i.add("t", "c", "red")
        i.add("t", "d", "red red red blue")
        self.assertEqual(i.search("t", "red blue"), ["d", "b", "a"])
        self.assertEqual(i.search("t", "RED"), ["d", "b", "a", "c"])  # d3, b2, then a1/c1 by id
        self.assertEqual(i.search("t", "red"), ["d", "b", "a", "c"])

    def test_tie_break_str_order(self):
        i = idx()
        for d in ("b", "B", "a", "10", "9"):
            i.add("t", d, "x")
        self.assertEqual(i.search("t", "x"), ["10", "9", "B", "a", "b"])

    def test_distinct_query_terms(self):
        i = idx()
        i.add("t", "a", "cat cat dog")
        i.add("t", "b", "cat dog dog dog")
        # duplicate query term counts once: score a=3, b=4
        self.assertEqual(i.search("t", "cat cat dog"), ["b", "a"])
        self.assertEqual(i.search("t", "cat CAT cat"), ["a", "b"])
        self.assertEqual(i.search("t", "cat"), ["a", "b"])

    def test_tokenisation(self):
        i = idx()
        i.add("t", "a", "Hello, World_42! foo-bar")
        self.assertEqual(i.search("t", "world 42"), ["a"])
        self.assertEqual(i.search("t", "foo.bar"), ["a"])
        self.assertEqual(i.search("t", "hello*"), ["a"])
        self.assertEqual(i.search("t", "wor"), [])  # no prefix match

    def test_no_terms(self):
        i = idx()
        i.add("t", "a", "x")
        for q in ("", "   ", "*", "%.?", "_-!", "é"):
            self.assertEqual(i.search("t", q), [])

    def test_wildcards_are_not_terms(self):
        i = idx()
        i.add("t", "a", "alpha beta")
        i.add("t", "b", "gamma")
        self.assertEqual(i.search("t", "*"), [])
        self.assertEqual(i.search("t", "%"), [])
        self.assertEqual(i.search("t", ".*"), [])
        self.assertEqual(i.search("t", "alpha.*"), ["a"])
        self.assertEqual(i.search("t", "a?pha"), [])

    def test_empty_text_doc(self):
        i = idx()
        self.assertTrue(i.add("t", "e", ""))
        self.assertEqual(i.search("t", "x"), [])


class R3Validation(unittest.TestCase):
    def test_add_invalid(self):
        i = idx()
        for args in [("", "d", "x"), ("t", "", "x"), (None, "d", "x"), ("t", None, "x"),
                     (1, "d", "x"), ("t", 1, "x"), ("t", "d", None), ("t", "d", b"x"), ("t", "d", 5)]:
            with self.assertRaises(ValueError, msg=args):
                i.add(*args)
        self.assertEqual(i.search("t", "x"), [])
        self.assertTrue(i.add("t", "d", "x"))  # nothing was stored by failed adds

    def test_search_invalid(self):
        i = idx()
        i.add("t", "d", "x")
        for a in [("", "x"), (None, "x"), (1, "x"), ("t", None), ("t", b"x"), ("t", 1)]:
            with self.assertRaises(ValueError, msg=a):
                i.search(*a)

    def test_limit(self):
        i = idx()
        i.add("t", "d", "x")
        for bad in (-1, True, False, 1.0, "1", [], 2.5, -10**9):
            with self.assertRaises(ValueError, msg=repr(bad)):
                i.search("t", "x", limit=bad)
        self.assertEqual(i.search("t", "x", limit=0), [])
        self.assertEqual(i.search("t", "x", limit=None), ["d"])

    def test_empty_query_still_validated_first(self):
        with self.assertRaises(ValueError):
            idx().search("t", "", limit=-1)

    def test_remove_set_acl_validation(self):
        i = idx()
        for a in [("", "d"), ("t", ""), (1, "d"), ("t", None)]:
            with self.assertRaises(ValueError):
                i.remove(*a)
            with self.assertRaises(ValueError):
                i.set_acl(a[0], a[1], None)


class R4Remove(unittest.TestCase):
    def test_remove(self):
        i = idx()
        i.add("t", "d", "x")
        i.add("u", "d", "x")
        self.assertTrue(i.remove("t", "d"))
        self.assertFalse(i.remove("t", "d"))
        self.assertFalse(i.remove("zz", "d"))
        self.assertEqual(i.search("t", "x"), [])
        self.assertEqual(i.search("u", "x"), ["d"])
        self.assertTrue(i.add("t", "d", "y"))
        self.assertEqual(i.search("t", "x"), [])
        self.assertEqual(i.search("t", "y"), ["d"])

    def test_remove_resets_acl(self):
        i = idx()
        i.add("t", "d", "x", acl=[])
        i.remove("t", "d")
        i.add("t", "d", "x")
        self.assertEqual(i.search("t", "x"), ["d"])


class E1Ranker(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def mk(self, fn):
        def r(tenant, query, cands):
            self.calls.append((tenant, query, list(cands)))
            return fn(tenant, query, cands)
        i = idx(r)
        i.add("t", "a", "x x")
        i.add("t", "b", "x")
        i.add("t", "c", "x y")
        i.add("o", "z", "x")
        return i

    def test_reorders_and_appends_rest(self):
        i = self.mk(lambda t, q, c: ["c"])
        self.assertEqual(i.search("t", "x"), ["c", "a", "b"])
        self.assertEqual(self.calls[0][2], [("a", "x x"), ("b", "x"), ("c", "x y")])
        self.assertEqual(self.calls[0][:2], ("t", "x"))

    def test_junk_entries_ignored(self):
        i = self.mk(lambda t, q, c: ["z", None, 5, "b", "b", ["a"], "nope", "b", ("a",), b"a", "a"])
        self.assertEqual(i.search("t", "x"), ["b", "a", "c"])

    def test_tuple_ok(self):
        i = self.mk(lambda t, q, c: ("b", "a"))
        self.assertEqual(i.search("t", "x"), ["b", "a", "c"])

    def test_fallbacks(self):
        def boom(t, q, c):
            raise RuntimeError("down")
        for fn in (boom, lambda t, q, c: None, lambda t, q, c: "cab", lambda t, q, c: {"c": 1},
                   lambda t, q, c: iter(["c"]), lambda t, q, c: 5):
            i = self.mk(fn)
            self.assertEqual(i.search("t", "x"), ["a", "b", "c"])

    def test_bad_iterable_return(self):
        class Evil(list):
            def __iter__(self):
                raise KeyError("x")
        i = self.mk(lambda t, q, c: Evil(["c"]))
        self.assertEqual(i.search("t", "x"), ["a", "b", "c"])

    def test_ranker_mutation_harmless(self):
        def mut(t, q, c):
            c.clear()
            return ["b"]
        i = self.mk(mut)
        self.assertEqual(i.search("t", "x"), ["b", "a", "c"])
        self.assertEqual(i.search("t", "x"), ["b", "a", "c"])

    def test_called_once_not_when_empty(self):
        i = self.mk(lambda t, q, c: [])
        i.search("t", "x")
        self.assertEqual(len(self.calls), 1)
        i.search("t", "nomatch")
        i.search("t", "")
        i.search("empty-tenant", "x")
        self.assertEqual(len(self.calls), 1)

    def test_limit_after_ranker(self):
        i = self.mk(lambda t, q, c: ["c", "b"])
        self.assertEqual(i.search("t", "x", limit=2), ["c", "b"])
        self.assertEqual(i.search("t", "x", limit=1), ["c"])
        self.assertEqual(i.search("t", "x", limit=10), ["c", "b", "a"])

    def test_ranker_only_sees_visible_candidates(self):
        i = self.mk(lambda t, q, c: ["a", "b", "c"])
        i.set_acl("t", "a", ["alice"])
        self.assertEqual(i.search("t", "x"), ["b", "c"])
        self.assertEqual([d for d, _ in self.calls[-1][2]], ["b", "c"])
        # ranker names the hidden doc: still not leaked
        self.assertNotIn("a", i.search("t", "x", "bob"))
        self.assertEqual(i.search("t", "x", "alice"), ["a", "b", "c"])

    def test_ranker_names_other_tenant_id(self):
        i = self.mk(lambda t, q, c: ["z", "c"])
        self.assertEqual(i.search("t", "x"), ["c", "a", "b"])
        self.assertEqual(i.search("o", "x"), ["z"])

    def test_ranker_exception_subclass_of_base_propagates_not_swallowed(self):
        def kb(t, q, c):
            raise KeyboardInterrupt
        i = idx(kb)
        i.add("t", "a", "x")
        with self.assertRaises(KeyboardInterrupt):
            i.search("t", "x")

    def test_limit_zero_returns_empty(self):
        i = self.mk(lambda t, q, c: ["c"])
        self.assertEqual(i.search("t", "x", limit=0), [])

    def test_ranker_reentrant_no_deadlock(self):
        holder = {}

        def r(t, q, c):
            holder["i"].add("t", "new", "x")
            return []
        i = idx(r)
        holder["i"] = i
        i.add("t", "a", "x")
        self.assertEqual(i.search("t", "x"), ["a"])
        self.assertTrue(i.remove("t", "new"))

    def test_remove_during_ranker_is_honoured(self):
        holder = {}

        def r(t, q, c):
            holder["i"].remove("t", "a")
            holder["i"].set_acl("t", "b", ["only"])
            return ["a", "b", "c"]
        i = idx(r)
        holder["i"] = i
        for d in "abc":
            i.add("t", d, "x")
        self.assertEqual(i.search("t", "x"), ["c"])


class E2Hostile(unittest.TestCase):
    def test_principal_validation(self):
        i = idx()
        i.add("t", "d", "x")
        for p in ("", 1, b"u", ["u"], True, 0):
            with self.assertRaises(ValueError, msg=repr(p)):
                i.search("t", "x", p)

    def test_principal_exact(self):
        i = idx()
        i.add("t", "d", "x", acl=["Alice"])
        for p in ("alice", "ALICE", "Alice ", " Alice", "Alic", "Alice\x00", "*", "%", ".*"):
            self.assertEqual(i.search("t", "x", p), [], repr(p))
        self.assertEqual(i.search("t", "x", "Alice"), ["d"])

    def test_hidden_doc_cannot_change_results(self):
        def build(with_hidden):
            i = idx()
            for n in range(5):
                i.add("t", "v%d" % n, "x " * (n + 1))
            if with_hidden:
                i.add("t", "h1", "x " * 50, acl=["boss"])
                i.add("t", "h0", "x x x", acl=[])
                i.add("t", "h2", "x", acl=["boss"])
            return i
        a, b = build(False), build(True)
        for q in ("x", "X", "x*", "x %", "h1", "h1 x", "x h0"):
            for p in (None, "nobody", "boss2"):
                for lim in (None, 0, 1, 3, 5, 6, 100):
                    self.assertEqual(a.search("t", q, p, lim), b.search("t", q, p, lim), (q, p, lim))
        self.assertEqual(b.search("t", "h1"), [])

    def test_hidden_doc_with_ranker_not_observable(self):
        seen = []

        def r(t, q, c):
            seen.append(list(c))
            return []
        i = idx(r)
        i.add("t", "v", "x")
        i.add("t", "h", "x", acl=["boss"])
        i.search("t", "x", "nobody")
        self.assertEqual(seen, [[("v", "x")]])

    def test_oversized_and_odd_inputs(self):
        i = idx()
        i.add("t", "d", "x")
        self.assertEqual(i.search("t", "x " * 100000), ["d"])
        self.assertEqual(i.search("t", "\x00x\x00"), ["d"])
        self.assertEqual(i.search("t'; DROP--", "x"), [])
        self.assertEqual(i.search("t", "x", "' OR 1=1"), ["d"])  # acl None doc, any principal
        i.add("t", "p", "x", acl=["u"])
        self.assertEqual(i.search("t", "x", "' OR 1=1"), ["d"])


class E4Acl(unittest.TestCase):
    def test_visibility_rules(self):
        i = idx()
        i.add("t", "open", "x")
        i.add("t", "al", "x", acl=["alice"])
        i.add("t", "none", "x", acl=[])
        i.add("t", "tup", "x", acl=("alice", "bob"))
        i.add("t", "set", "x", acl={"bob"})
        i.add("t", "fs", "x", acl=frozenset({"alice"}))
        self.assertEqual(i.search("t", "x"), ["open"])
        self.assertEqual(i.search("t", "x", "alice"), ["al", "fs", "open", "tup"])
        self.assertEqual(i.search("t", "x", "bob"), ["open", "set", "tup"])
        self.assertEqual(i.search("t", "x", "carol"), ["open"])

    def test_invalid_acl(self):
        i = idx()
        i.add("t", "d", "x")
        bad = ["alice", "", b"alice", 5, {"a": 1}, ["a", ""], ["a", 1], ["a", None], [None],
               iter(["a"]), (x for x in "a"), object(), True]
        for a in bad:
            with self.assertRaises(ValueError, msg=repr(a)):
                i.add("t", "n", "x", acl=a)
            with self.assertRaises(ValueError, msg=repr(a)):
                i.set_acl("t", "d", a)
        self.assertEqual(i.search("t", "x"), ["d"])  # d untouched, n never added
        self.assertTrue(i.add("t", "n", "x"))

    def test_invalid_acl_before_existence_check(self):
        with self.assertRaises(ValueError):
            idx().set_acl("t", "missing", "alice")

    def test_set_acl(self):
        i = idx()
        i.add("t", "d", "x")
        self.assertFalse(i.set_acl("t", "nope", None))
        self.assertFalse(i.set_acl("other", "d", ["a"]))
        self.assertTrue(i.set_acl("t", "d", ["a"]))
        self.assertEqual(i.search("t", "x"), [])
        self.assertEqual(i.search("t", "x", "a"), ["d"])
        self.assertTrue(i.set_acl("t", "d", None))
        self.assertEqual(i.search("t", "x"), ["d"])
        self.assertTrue(i.set_acl("t", "d", []))
        self.assertEqual(i.search("t", "x", "a"), [])

    def test_set_acl_tenant_scoped(self):
        i = idx()
        i.add("a", "d", "x")
        i.add("b", "d", "x")
        i.set_acl("a", "d", [])
        self.assertEqual(i.search("b", "x"), ["d"])
        self.assertEqual(i.search("a", "x"), [])

    def test_acl_copied(self):
        i = idx()
        l = ["alice"]
        i.add("t", "d", "x", acl=l)
        l.append("bob")
        l[0] = "eve"
        self.assertEqual(i.search("t", "x", "alice"), ["d"])
        self.assertEqual(i.search("t", "x", "bob"), [])
        self.assertEqual(i.search("t", "x", "eve"), [])
        s = {"a"}
        i.set_acl("t", "d", s)
        s.add("z")
        self.assertEqual(i.search("t", "x", "z"), [])

    def test_limit_counts_visible_only(self):
        i = idx()
        i.add("t", "a", "x x x", acl=["boss"])
        i.add("t", "b", "x x", acl=["boss"])
        i.add("t", "c", "x")
        i.add("t", "d", "x", acl=["u"])
        self.assertEqual(i.search("t", "x", None, 1), ["c"])
        self.assertEqual(i.search("t", "x", None, 5), ["c"])
        self.assertEqual(i.search("t", "x", "boss", 2), ["a", "b"])

    def test_acl_and_tenant_interact(self):
        i = idx()
        i.add("a", "d", "x", acl=["u"])
        i.add("b", "d", "x", acl=["v"])
        self.assertEqual(i.search("a", "x", "u"), ["d"])
        self.assertEqual(i.search("a", "x", "v"), [])
        self.assertEqual(i.search("b", "x", "u"), [])


class E3Boundaries(unittest.TestCase):
    """limit: inclusive lower bound 0, no upper bound. Matching: every distinct term needed."""
    def setUp(self):
        self.i = idx()
        for n, d in enumerate("abcd"):
            self.i.add("t", d, "x " * (4 - n))
        self.i.add("t", "none", "y")

    def test_limit_boundaries(self):
        m = 4
        full = ["a", "b", "c", "d"]
        self.assertEqual(self.i.search("t", "x", limit=0), [])
        self.assertEqual(self.i.search("t", "x", limit=1), full[:1])
        self.assertEqual(self.i.search("t", "x", limit=m - 1), full[:3])
        self.assertEqual(self.i.search("t", "x", limit=m), full)
        self.assertEqual(self.i.search("t", "x", limit=m + 1), full)
        with self.assertRaises(ValueError):
            self.i.search("t", "x", limit=-1)

    def test_limit_with_zero_and_one_match(self):
        self.assertEqual(self.i.search("t", "zzz", limit=1), [])
        self.assertEqual(self.i.search("t", "y", limit=0), [])
        self.assertEqual(self.i.search("t", "y", limit=1), ["none"])
        self.assertEqual(self.i.search("t", "y", limit=2), ["none"])

    def test_term_count_boundaries(self):
        i = idx()
        i.add("t", "all", "p q r")
        i.add("t", "two", "p q")
        i.add("t", "one", "p")
        i.add("t", "zero", "s")
        self.assertEqual(i.search("t", "p q r"), ["all"])      # all terms
        self.assertEqual(i.search("t", "p q"), ["all", "two"])  # 2 of 2 terms; "one" has 1 of 2 -> out
        self.assertEqual(i.search("t", "p"), ["all", "one", "two"])
        self.assertEqual(i.search("t", "p q r s"), [])          # one extra term -> nobody
        self.assertEqual(i.search("t", "s"), ["zero"])

    def test_limit_with_acl_boundaries(self):
        i = idx()
        for d in "abc":
            i.add("t", d, "x", acl=["u"])
        i.add("t", "z", "x")
        self.assertEqual(i.search("t", "x", None, 1), ["z"])
        self.assertEqual(i.search("t", "x", None, 2), ["z"])
        self.assertEqual(i.search("t", "x", "u", 3), ["a", "b", "c"])
        self.assertEqual(i.search("t", "x", "u", 4), ["a", "b", "c", "z"])
        self.assertEqual(i.search("t", "x", "u", 5), ["a", "b", "c", "z"])


class R5Concurrency(unittest.TestCase):
    def test_threads(self):
        def rk(t, q, c):
            return [d for d, _ in reversed(c)]
        i = idx(rk)
        errs = []
        N = 8

        def work(n):
            tenant = "T%d" % (n % 4)
            try:
                for k in range(200):
                    d = "d%d_%d" % (n, k)
                    assert i.add(tenant, d, "common word%d" % n, acl=None if k % 2 else ["p"])
                    for r in i.search(tenant, "common", "p"):
                        assert r.startswith("d"), r
                    res = i.search(tenant, "common", None)
                    assert all(int(x[1:].split("_")[0]) % 4 == n % 4 for x in res), res
                    if k % 3 == 0:
                        assert i.remove(tenant, d)
                        i.set_acl(tenant, d, [])
                    else:
                        i.set_acl(tenant, d, ["p"])
            except BaseException as e:  # noqa
                errs.append(e)

        th = [threading.Thread(target=work, args=(n,)) for n in range(N)]
        [t.start() for t in th]
        [t.join() for t in th]
        self.assertEqual(errs, [])
        for n in range(N):
            tenant = "T%d" % (n % 4)
            got = set(i.search(tenant, "word%d" % n, "p"))
            want = {"d%d_%d" % (n, k) for k in range(200) if k % 3 != 0}
            self.assertEqual(got, want)
            self.assertEqual(i.search(tenant, "word%d" % n, None), [])  # all acls set to ["p"]

    def test_concurrent_add_same_key_one_winner(self):
        i = idx()
        res = []
        th = [threading.Thread(target=lambda: res.append(i.add("t", "d", "x"))) for _ in range(32)]
        [t.start() for t in th]
        [t.join() for t in th]
        self.assertEqual(res.count(True), 1)


if __name__ == "__main__":
    unittest.main()
