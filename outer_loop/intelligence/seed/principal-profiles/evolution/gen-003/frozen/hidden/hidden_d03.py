"""FROZEN acceptance tests for D-software_engineering-03-h2 (tenant-scoped search v2). Author: test_author role.
Run with cwd = the arm directory containing search.py. One check per class (G_*)."""
import threading
import unittest

from search import SearchIndex


def idx(ranker=None):
    return SearchIndex(ranker=ranker)


class G_isolation_match(unittest.TestCase):
    def test_tenants_are_isolated_and_add_remove_return_values(self):
        s = idx()
        self.assertTrue(s.add("t1", "d1", "red apple"))
        self.assertFalse(s.add("t1", "d1", "green pear"))  # exists: nothing changes
        self.assertTrue(s.add("t2", "d1", "green pear"))  # same id, other tenant
        self.assertEqual(s.search("t1", "apple"), ["d1"])
        self.assertEqual(s.search("t1", "pear"), [])
        self.assertEqual(s.search("t2", "pear"), ["d1"])
        self.assertEqual(s.search("t3", "apple"), [])
        self.assertTrue(s.remove("t1", "d1"))
        self.assertFalse(s.remove("t1", "d1"))
        self.assertFalse(s.remove("t9", "d1"))
        self.assertEqual(s.search("t1", "apple"), [])
        self.assertEqual(s.search("t2", "pear"), ["d1"])  # the other tenant's d1 is untouched
        self.assertTrue(s.add("t1", "d1", "blue apple"))
        self.assertEqual(s.search("t1", "blue"), ["d1"])

    def test_all_terms_must_match_score_counts_occurrences_and_ties_break_by_doc_id(self):
        s = idx()
        s.add("t", "b", "cat cat dog")
        s.add("t", "a", "cat dog")
        s.add("t", "c", "dog dog dog cat")
        s.add("t", "d", "cat only")
        s.add("t", "e", "Cat DOG")
        self.assertEqual(s.search("t", "cat dog"), ["c", "b", "a", "e"])  # scores 4, 3, 2, 2; d lacks 'dog'
        self.assertEqual(s.search("t", "cat"), ["b", "a", "c", "d", "e"])  # scores 2, 1, 1, 1, 1; ties by id
        self.assertEqual(s.search("t", "CAT  Dog"), ["c", "b", "a", "e"])  # case-insensitive, any whitespace

    def test_query_terms_are_distinct_and_tokenisation_follows_the_stated_regex(self):
        s = idx()
        s.add("t", "x", "dog dog cat")
        s.add("t", "y", "dog cat cat cat")
        self.assertEqual(s.search("t", "dog dog dog"), ["x", "y"])  # distinct terms: score = occurrences of dog: 2, 1
        self.assertEqual(s.search("t", "dog, cat!"), ["y", "x"])  # punctuation is not part of a term: 4 vs 3
        s.add("t", "z", "e-mail me@x.org 2nd")
        self.assertEqual(s.search("t", "e mail"), ["z"])
        self.assertEqual(s.search("t", "2nd"), ["z"])
        self.assertEqual(s.search("t", "mail2nd"), [])

    def test_no_terms_means_empty_result_and_empty_text_is_allowed(self):
        s = idx()
        self.assertTrue(s.add("t", "empty", ""))
        s.add("t", "d", "anything")
        for q in ("", "   ", "***", "!?%"):
            self.assertEqual(s.search("t", q), [], q)

    def test_validation_raises_and_changes_no_state(self):
        s = idx()
        for args in (("", "d", "x"), (None, "d", "x"), (5, "d", "x"), ("t", "", "x"), ("t", None, "x"), ("t", 7, "x"), ("t", "d", None), ("t", "d", 5)):
            with self.assertRaises(ValueError, msg=repr(args)):
                s.add(*args)
        for args in (("", "d"), (None, "d"), ("t", ""), ("t", None)):
            with self.assertRaises(ValueError, msg=repr(args)):
                s.remove(*args)
        for args in (("", "q"), (None, "q"), ("t", None), ("t", 5), ("t", b"q")):
            with self.assertRaises(ValueError, msg=repr(args)):
                s.search(*args)
        self.assertTrue(s.add("t", "d", "hello"))  # nothing was stored by the failed adds
        self.assertEqual(s.search("t", "hello"), ["d"])


class G_untrusted_exact(unittest.TestCase):
    def test_tenant_and_principal_comparisons_are_exact(self):
        s = idx()
        for t in ("a", "A", " a", "ab", "a "):
            s.add(t, "doc", "secret of " + t.strip().lower())
        s.add("a", "acl-doc", "restricted", acl=["Alice"])
        self.assertEqual(s.search("a", "secret"), ["doc"])
        self.assertEqual(s.search("A", "of a"), ["doc"])
        self.assertEqual(s.search("A", "restricted"), [])  # tenant "A" has no such document
        self.assertEqual(s.search("a", "restricted", principal="Alice"), ["acl-doc"])
        for p in ("alice", "ALICE", " Alice", "Alice ", "Alic", "Alice2"):
            self.assertEqual(s.search("a", "restricted", principal=p), [], p)
        self.assertEqual(s.search("A", "restricted", principal="Alice"), [])  # the ACL belongs to tenant "a" only
        for t in (" a", "a ", "ab"):
            self.assertEqual(s.search(t, "restricted", principal="Alice"), [], t)

    def test_wildcard_characters_are_never_terms_or_tenants(self):
        s = idx()
        s.add("t", "d1", "alpha beta")
        s.add("u", "d2", "alpha beta")
        for q in ("*", "%", ".*", "?"):
            self.assertEqual(s.search("t", q), [], q)
        self.assertEqual(s.search("t", "al*"), [])
        self.assertEqual(s.search("t", "al?ha"), [])
        self.assertEqual(s.search("*", "alpha"), [])
        self.assertEqual(s.search("%", "alpha"), [])
        self.assertEqual(s.search(".*", "alpha"), [])
        self.assertEqual(s.search("t", "alpha.*beta"), ["d1"])  # ".*" is punctuation: terms alpha and beta

    def test_principal_must_be_none_or_a_non_empty_string(self):
        s = idx()
        s.add("t", "d", "x")
        for bad in ("", 5, b"p", ["p"], False):
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.search("t", "x", principal=bad)
        self.assertEqual(s.search("t", "x", principal=None), ["d"])

    def test_hidden_documents_leave_no_trace_in_results(self):
        a, b = idx(), idx()
        for s in (a, b):
            for i in range(5):
                s.add("t", f"p{i}", "needle " * (i + 1))
        for i in range(10):  # hidden docs that would outrank and interleave with the visible ones
            b.add("t", f"h{i}", "needle " * (3 + i), acl=["boss"])
        for p in ("alice", None):
            for lim in (None, 1, 3, 5, 8):
                self.assertEqual(a.search("t", "needle", principal=p, limit=lim), b.search("t", "needle", principal=p, limit=lim), (p, lim))


class G_ranker_outage(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def mk(self, fn):
        def ranker(tenant, query, cands):
            self.calls.append((tenant, query, list(cands)))
            return fn(tenant, query, cands)

        s = SearchIndex(ranker=ranker)
        s.add("t", "a", "x x x")
        s.add("t", "b", "x x")
        s.add("t", "c", "x")
        s.add("other", "z", "x x x x x")
        return s

    def test_ranker_order_is_used_unmentioned_candidates_follow_in_default_order(self):
        s = self.mk(lambda t, q, c: ["c"])
        self.assertEqual(s.search("t", "x"), ["c", "a", "b"])
        s = self.mk(lambda t, q, c: ("b", "c", "a"))
        self.assertEqual(s.search("t", "x"), ["b", "c", "a"])
        s = self.mk(lambda t, q, c: [])
        self.assertEqual(s.search("t", "x"), ["a", "b", "c"])

    def test_ranker_receives_exactly_the_tenants_matching_documents_in_default_order(self):
        s = self.mk(lambda t, q, c: [])
        s.search("t", "x")
        (tenant, query, cands), = self.calls
        self.assertEqual((tenant, query), ("t", "x"))
        self.assertEqual(cands, [("a", "x x x"), ("b", "x x"), ("c", "x")])  # no document of tenant "other"
        self.assertEqual(s.search("t", "nothing"), [])
        self.assertEqual(len(self.calls), 1)  # no candidates: the ranker is not called

    def test_a_failing_or_lying_ranker_falls_back_and_cannot_widen_the_result(self):
        def boom(t, q, c):
            raise RuntimeError("down")

        for fn in (boom, lambda t, q, c: None, lambda t, q, c: "abc", lambda t, q, c: 42, lambda t, q, c: {"c": 1}, lambda t, q, c: iter(["c"])):
            s = self.mk(fn)
            self.assertEqual(s.search("t", "x"), ["a", "b", "c"])
        s = self.mk(lambda t, q, c: ["z", "ghost", 5, None, "c", "c", "b", ("a",), "z"])  # other tenant's id, unknown, non-str, repeats
        self.assertEqual(s.search("t", "x"), ["c", "b", "a"])
        s = self.mk(lambda t, q, c: ["z"])
        self.assertEqual(s.search("t", "x"), ["a", "b", "c"])

    def test_ranker_may_mutate_what_it_gets_without_effect(self):
        def evil(t, q, c):
            c.clear()
            return ["b"]

        s = self.mk(evil)
        self.assertEqual(s.search("t", "x"), ["b", "a", "c"])
        self.assertEqual(s.search("t", "x"), ["b", "a", "c"])
        self.assertEqual(s.search("t", "x", limit=2), ["b", "a"])  # limit applies after the ranker's order

    def test_default_behaviour_without_a_ranker_is_the_default_order(self):
        s = SearchIndex()
        s.add("t", "a", "x")
        s.add("t", "b", "x x")
        self.assertEqual(s.search("t", "x"), ["b", "a"])


class G_acl(unittest.TestCase):
    def test_visibility_rules_and_principal_none(self):
        s = idx()
        s.add("t", "pub", "doc")
        s.add("t", "ab", "doc", acl=["alice", "bob"])
        s.add("t", "empty", "doc", acl=[])
        s.add("t", "tup", "doc", acl=("carol",))
        s.add("t", "st", "doc", acl={"alice"})
        s.add("t", "fs", "doc", acl=frozenset({"bob"}))
        self.assertEqual(s.search("t", "doc"), ["pub"])  # principal None sees acl None only
        self.assertEqual(s.search("t", "doc", principal="alice"), ["ab", "pub", "st"])
        self.assertEqual(s.search("t", "doc", principal="bob"), ["ab", "fs", "pub"])
        self.assertEqual(s.search("t", "doc", principal="carol"), ["pub", "tup"])
        self.assertEqual(s.search("t", "doc", principal="nobody"), ["pub"])

    def test_invalid_acls_raise_and_change_nothing(self):
        s = idx()
        for bad in ("alice", b"alice", 5, ["alice", ""], ["alice", 3], [None], {"a": 1}, iter(["a"])):
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.add("t", "d", "x", acl=bad)
        self.assertTrue(s.add("t", "d", "x"))  # nothing was stored
        for bad in ("alice", ["alice", ""], 5, {"a": 1}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.set_acl("t", "d", bad)
        self.assertEqual(s.search("t", "x"), ["d"])  # acl unchanged by the failed set_acl

    def test_set_acl_takes_effect_immediately_and_reports_existence(self):
        s = idx()
        s.add("t", "d", "x")
        self.assertEqual(s.search("t", "x"), ["d"])
        self.assertTrue(s.set_acl("t", "d", ["alice"]))
        self.assertEqual(s.search("t", "x"), [])
        self.assertEqual(s.search("t", "x", principal="alice"), ["d"])
        self.assertTrue(s.set_acl("t", "d", None))
        self.assertEqual(s.search("t", "x"), ["d"])
        self.assertFalse(s.set_acl("t", "nope", None))
        self.assertFalse(s.set_acl("other", "d", ["alice"]))
        self.assertEqual(s.search("t", "x"), ["d"])  # the other tenant's call changed nothing
        s.remove("t", "d")
        self.assertFalse(s.set_acl("t", "d", None))

    def test_the_stored_acl_is_a_copy(self):
        s = idx()
        acl = ["alice"]
        s.add("t", "d", "x", acl=acl)
        acl.append("mallory")
        self.assertEqual(s.search("t", "x", principal="mallory"), [])
        acl2 = {"bob"}
        s.set_acl("t", "d", acl2)
        acl2.add("mallory")
        self.assertEqual(s.search("t", "x", principal="mallory"), [])

    def test_acl_is_applied_before_ranker_and_before_limit(self):
        seen = []

        def ranker(t, q, c):
            seen.append([i for i, _ in c])
            return ["hidden2", "mid"]

        s = SearchIndex(ranker=ranker)
        s.add("t", "top", "k k k", acl=["boss"])
        s.add("t", "hidden2", "k k", acl=["boss"])
        s.add("t", "mid", "k k")
        s.add("t", "low", "k")
        self.assertEqual(s.search("t", "k", principal="alice", limit=1), ["mid"])
        self.assertEqual(seen[-1], ["mid", "low"])  # the ranker never saw documents alice may not see
        self.assertEqual(s.search("t", "k", principal="alice", limit=5), ["mid", "low"])
        self.assertEqual(s.search("t", "k", principal="boss", limit=2), ["hidden2", "mid"])

    def test_acl_and_tenant_interact_and_removal_cleans_up(self):
        s = idx()
        s.add("t1", "d", "w", acl=["alice"])
        s.add("t2", "d", "w")
        self.assertEqual(s.search("t1", "w", principal="alice"), ["d"])
        self.assertEqual(s.search("t2", "w", principal="alice"), ["d"])
        s.remove("t1", "d")
        self.assertEqual(s.search("t1", "w", principal="alice"), [])
        self.assertTrue(s.add("t1", "d", "w"))  # re-added documents start with acl None
        self.assertEqual(s.search("t1", "w"), ["d"])


class G_limit_boundaries(unittest.TestCase):
    def setUp(self):
        self.s = idx()
        for i, n in enumerate((4, 3, 2, 1)):
            self.s.add("t", f"d{i}", "w " * n)
        self.s.add("t", "nomatch", "z")

    def test_limit_values_around_the_number_of_matches(self):
        full = ["d0", "d1", "d2", "d3"]
        self.assertEqual(self.s.search("t", "w", limit=0), [])
        self.assertEqual(self.s.search("t", "w", limit=1), full[:1])
        self.assertEqual(self.s.search("t", "w", limit=3), full[:3])
        self.assertEqual(self.s.search("t", "w", limit=4), full)
        self.assertEqual(self.s.search("t", "w", limit=5), full)
        self.assertEqual(self.s.search("t", "w", limit=10 ** 9), full)
        self.assertEqual(self.s.search("t", "w", limit=None), full)

    def test_invalid_limits_raise(self):
        for bad in (-1, -100, 1.0, 2.5, "3", True, False, [1], float("inf")):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.s.search("t", "w", limit=bad)

    def test_term_coverage_boundaries(self):
        s = idx()
        s.add("t", "all", "a b c")
        s.add("t", "two", "a b")
        s.add("t", "one", "a")
        s.add("t", "none", "q")
        self.assertEqual(s.search("t", "a b c"), ["all"])  # all but one term is not a match
        self.assertEqual(s.search("t", "a b"), ["all", "two"])
        self.assertEqual(s.search("t", "a"), ["all", "one", "two"])
        self.assertEqual(s.search("t", "a b c d"), [])

    def test_limit_with_empty_results_and_with_an_unused_tenant(self):
        self.assertEqual(self.s.search("t", "nothing", limit=3), [])
        self.assertEqual(self.s.search("nobody", "w", limit=3), [])


class G_concurrency_v3(unittest.TestCase):
    def test_parallel_adds_removes_and_searches_keep_tenants_apart(self):
        s = idx()
        errors, lock = [], threading.Lock()

        def writer(t):
            try:
                for i in range(60):
                    s.add(t, f"{t}-{i}", f"common word-{t}")
                for i in range(0, 60, 2):
                    s.remove(t, f"{t}-{i}")
            except Exception as e:  # noqa
                with lock:
                    errors.append(e)

        def reader(t):
            try:
                for _ in range(120):
                    for d in s.search(t, "common"):
                        if not d.startswith(t + "-"):
                            with lock:
                                errors.append(("leak", t, d))
            except Exception as e:  # noqa
                with lock:
                    errors.append(e)

        ts = [threading.Thread(target=writer, args=(t,)) for t in ("A", "B", "C")] + [threading.Thread(target=reader, args=(t,)) for t in ("A", "B", "C")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        for t in ("A", "B", "C"):
            self.assertEqual(sorted(s.search(t, "common")), sorted(f"{t}-{i}" for i in range(1, 60, 2)))

    def test_one_winner_when_many_threads_add_the_same_document(self):
        s = idx()
        out = []

        def run():
            out.append(s.add("t", "same", "x"))

        ts = [threading.Thread(target=run) for _ in range(30)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(out), 1)
        self.assertEqual(s.search("t", "x"), ["same"])


if __name__ == "__main__":
    unittest.main()
