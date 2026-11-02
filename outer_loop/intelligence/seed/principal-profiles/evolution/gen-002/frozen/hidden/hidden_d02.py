"""FROZEN acceptance tests for D-software_engineering-02-h1 (webhook processor v2). Author: test_author role.
Run with cwd = the arm directory containing webhook.py. One check per class (G_*)."""
import random
import threading
import unittest

from webhook import WebhookProcessor


def ev(i, seq, stream="s", tenant="t1", payload=None):
    return {"id": i, "stream": stream, "tenant": tenant, "seq": seq, "payload": payload}


class Handler:
    """Records successful calls; ids in `fail` raise while they are listed (the test removes them to 'fix' them)."""

    def __init__(self, fail=()):
        self.ok, self.calls, self.fail = [], [], set(fail)

    def __call__(self, e):
        self.calls.append(e["id"])
        if e["id"] in self.fail:
            raise RuntimeError("boom " + e["id"])
        self.ok.append((e["tenant"], e["stream"], e["id"]))


def make(fail=(), max_buffer=100):
    h = Handler(fail)
    return WebhookProcessor(h, max_buffer=max_buffer), h


def ids(h, tenant="t1", stream="s"):
    return [i for t, s, i in h.ok if (t, s) == (tenant, stream)]


class G_tenant_regression(unittest.TestCase):
    def test_dedupe_retry_buffered_and_stale_and_slot_rules(self):
        p, h = make()
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual(p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(p.receive(ev("other", 1)), "rejected")  # stale seq, new id
        self.assertEqual(p.receive(ev("c", 3)), "buffered")
        self.assertEqual(p.receive(ev("c", 3)), "duplicate")
        self.assertEqual(p.receive(ev("c2", 3)), "rejected")  # slot held by c
        self.assertEqual(p.receive(ev("b", 2)), "processed")
        self.assertEqual(ids(h), ["a", "b", "c"])
        self.assertEqual(h.calls, ["a", "b", "c"])

    def test_same_id_in_two_tenants_is_two_events_and_order_is_per_tenant_stream(self):
        p, h = make()
        self.assertEqual(p.receive(ev("x", 1, tenant="A")), "processed")
        self.assertEqual(p.receive(ev("x", 1, tenant="B")), "processed")
        self.assertEqual(p.receive(ev("x", 1, tenant="A")), "duplicate")
        self.assertEqual(p.receive(ev("y", 2, tenant="A", stream="s2")), "buffered")  # s2 of A starts at 1
        self.assertEqual(p.receive(ev("z", 1, tenant="B", stream="s2")), "processed")
        self.assertEqual(p.receive(ev("y1", 1, tenant="A", stream="s2")), "processed")
        self.assertEqual(ids(h, "A", "s2"), ["y1", "y"])
        self.assertEqual(ids(h, "B", "s2"), ["z"])

    def test_gap_fill_releases_in_order_and_sequence_starts_at_one(self):
        p, h = make()
        for i, q in (("e4", 4), ("e2", 2), ("e3", 3)):
            self.assertEqual(p.receive(ev(i, q)), "buffered")
        self.assertEqual(h.ok, [])
        self.assertEqual(p.receive(ev("e1", 1)), "processed")
        self.assertEqual(ids(h), ["e1", "e2", "e3", "e4"])

    def test_validation_rejects_and_changes_no_state(self):
        p, h = make()
        bad = [
            {"id": "a", "stream": "s", "seq": 1},                      # tenant missing
            ev("a", 1, tenant=""), ev("a", 1, tenant=7), ev("a", 1, tenant=None),
            ev("", 1), ev(None, 1), ev(5, 1), ev("a", 1, stream=""), ev("a", 1, stream=3),
            ev("a", 0), ev("a", -1), ev("a", 1.0), ev("a", "1"), ev("a", True), ev("a", None),
            {"id": "a", "tenant": "t1", "stream": "s"},
        ]
        for b in bad:
            self.assertEqual(p.receive(b), "rejected", b)
        self.assertEqual(h.calls, [])
        self.assertEqual(p.receive(ev("a", 1)), "processed")  # nothing was remembered by the rejects
        self.assertEqual(ids(h), ["a"])


class G_handler_failure(unittest.TestCase):
    def test_failed_event_leaves_no_trace_and_a_retry_is_handled_afresh(self):
        p, h = make(fail={"a"})
        self.assertEqual(p.receive(ev("a", 1)), "failed")
        self.assertEqual(h.ok, [])
        self.assertEqual(p.receive(ev("a", 1)), "failed")  # not a duplicate: it was never remembered
        h.fail.clear()
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual(p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(ids(h), ["a"])

    def test_failure_does_not_advance_the_sequence_or_disturb_the_buffer(self):
        p, h = make(fail={"a"})
        self.assertEqual(p.receive(ev("b", 2)), "buffered")
        self.assertEqual(p.receive(ev("a", 1)), "failed")
        self.assertEqual(h.ok, [])  # b is still held: seq 1 was not handled
        self.assertEqual(p.receive(ev("b", 2)), "duplicate")
        self.assertEqual(p.receive(ev("c", 3)), "buffered")
        h.fail.clear()
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual(ids(h), ["a", "b", "c"])

    def test_a_failed_seq_slot_is_not_taken_by_a_different_event(self):
        p, h = make(fail={"a"})
        self.assertEqual(p.receive(ev("a", 1)), "failed")
        self.assertEqual(p.receive(ev("a2", 1)), "processed")  # seq 1 is still open, a different id may fill it
        self.assertEqual(p.receive(ev("a", 1)), "rejected")  # seq 1 is handled now; a was never remembered, so it is stale
        self.assertEqual(ids(h)[0], "a2")

    def test_failure_is_scoped_to_its_tenant_and_stream(self):
        p, h = make(fail={"bad"})
        self.assertEqual(p.receive(ev("bad", 1, tenant="A")), "failed")
        self.assertEqual(p.receive(ev("ok", 1, tenant="B")), "processed")
        self.assertEqual(p.receive(ev("ok2", 1, tenant="A", stream="other")), "processed")
        self.assertEqual(p.receive(ev("bad", 1, tenant="B", stream="s3")), "failed")  # same id, other tenant, fails on its own
        h.fail.clear()
        self.assertEqual(p.receive(ev("bad", 1, tenant="A")), "processed")

    def test_any_exception_type_counts_as_failure(self):
        class E(Exception):
            pass

        calls = []

        def hd(e):
            calls.append(e["id"])
            if len(calls) == 1:
                raise E("x")

        p = WebhookProcessor(hd)
        self.assertEqual(p.receive(ev("a", 1)), "failed")
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual(calls, ["a", "a"])


class G_drain_failure(unittest.TestCase):
    def setUp(self):
        self.p, self.h = make(fail={"b"})
        self.p.receive(ev("b", 2))
        self.p.receive(ev("c", 3))
        self.p.receive(ev("d", 4))

    def test_incoming_event_is_processed_and_drain_stops_at_the_failing_held_event(self):
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(ids(self.h), ["a"])
        self.assertEqual(self.h.calls, ["a", "b"])  # c and d were not even attempted

    def test_stuck_event_stays_remembered_and_keeps_its_slot_and_flush_resumes(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("b", 2)), "duplicate")
        self.assertEqual(self.p.receive(ev("b2", 2)), "rejected")  # slot still held by b
        self.assertEqual(self.p.flush("t1", "s"), 0)  # b still fails
        self.assertEqual(ids(self.h), ["a"])
        self.h.fail.clear()
        self.assertEqual(self.p.flush("t1", "s"), 3)  # b, c, d
        self.assertEqual(ids(self.h), ["a", "b", "c", "d"])
        self.assertEqual(self.p.flush("t1", "s"), 0)
        self.assertEqual(self.p.receive(ev("d", 4)), "duplicate")
        self.assertEqual(self.p.receive(ev("e", 5)), "processed")

    def test_flush_stops_at_the_first_failure_and_reports_only_what_it_handled(self):
        self.p.receive(ev("a", 1))
        self.h.fail = {"c"}  # b now succeeds, c fails
        self.assertEqual(self.p.flush("t1", "s"), 1)
        self.assertEqual(ids(self.h), ["a", "b"])
        self.h.fail = set()
        self.assertEqual(self.p.flush("t1", "s"), 2)
        self.assertEqual(ids(self.h), ["a", "b", "c", "d"])

    def test_flush_of_unknown_or_other_tenant_stream_is_zero_and_harmless(self):
        self.p.receive(ev("a", 1))
        self.h.fail.clear()
        self.assertEqual(self.p.flush("t1", "nope"), 0)
        self.assertEqual(self.p.flush("nope", "s"), 0)
        self.assertEqual(self.p.flush("t1", "s"), 3)

    def test_a_later_event_is_held_behind_a_stuck_head_and_flush_releases_everything(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("e", 5)), "buffered")  # held behind the stuck head
        self.h.fail.clear()
        self.assertEqual(self.p.flush("t1", "s"), 4)
        self.assertEqual(ids(self.h), ["a", "b", "c", "d", "e"])

    def test_receive_does_not_drain_by_itself_when_a_duplicate_arrives(self):
        self.p.receive(ev("a", 1))
        self.h.fail.clear()
        self.assertEqual(self.p.receive(ev("c", 3)), "duplicate")  # duplicates never trigger a drain
        self.assertEqual(ids(self.h), ["a"])


class G_buffer_bound(unittest.TestCase):
    def test_rejected_over_bound_is_not_remembered_and_retry_is_judged_afresh(self):
        p, h = make(max_buffer=2)
        self.assertEqual(p.receive(ev("e2", 2)), "buffered")
        self.assertEqual(p.receive(ev("e3", 3)), "buffered")
        self.assertEqual(p.receive(ev("e4", 4)), "rejected")
        self.assertEqual(p.receive(ev("e4", 4)), "rejected")  # still not a duplicate
        self.assertEqual(p.receive(ev("e1", 1)), "processed")  # drains e2, e3
        self.assertEqual(ids(h), ["e1", "e2", "e3"])
        self.assertEqual(p.receive(ev("e4", 4)), "processed")  # now next in order
        self.assertEqual(ids(h), ["e1", "e2", "e3", "e4"])

    def test_next_in_order_is_never_rejected_for_buffer_reasons_even_with_zero_buffer(self):
        p, h = make(max_buffer=0)
        self.assertEqual(p.receive(ev("e2", 2)), "rejected")
        self.assertEqual(p.receive(ev("e1", 1)), "processed")
        self.assertEqual(p.receive(ev("e2", 2)), "processed")
        self.assertEqual(ids(h), ["e1", "e2"])

    def test_the_bound_is_per_tenant_and_stream_and_counts_only_held_events(self):
        p, h = make(max_buffer=1)
        self.assertEqual(p.receive(ev("a2", 2, tenant="A")), "buffered")
        self.assertEqual(p.receive(ev("b2", 2, tenant="B")), "buffered")
        self.assertEqual(p.receive(ev("a2s", 2, tenant="A", stream="s2")), "buffered")
        self.assertEqual(p.receive(ev("a3", 3, tenant="A")), "rejected")
        self.assertEqual(p.receive(ev("a1", 1, tenant="A")), "processed")  # releases a2
        self.assertEqual(p.receive(ev("a4", 4, tenant="A")), "buffered")  # room again; handled events never count
        self.assertEqual(p.receive(ev("a5", 5, tenant="A")), "rejected")

    def test_a_stuck_event_still_counts_against_the_bound(self):
        p, h = make(fail={"b"}, max_buffer=2)
        p.receive(ev("b", 2))
        p.receive(ev("c", 3))
        self.assertEqual(p.receive(ev("a", 1)), "processed")  # b fails: b and c stay held
        self.assertEqual(p.receive(ev("d", 4)), "rejected")
        h.fail.clear()
        self.assertEqual(p.flush("t1", "s"), 2)
        self.assertEqual(p.receive(ev("d", 4)), "processed")


class G_concurrency_v2(unittest.TestCase):
    def test_exactly_once_and_in_order_under_threads_duplicates_and_first_attempt_failures(self):
        rnd = random.Random(20261102)
        tenants, per = ["A", "B", "C"], 30
        attempts, order, lock = {}, {}, threading.Lock()

        def handler(e):
            k = (e["tenant"], e["id"])
            with lock:
                attempts[k] = attempts.get(k, 0) + 1
                if attempts[k] == 1:
                    raise RuntimeError("first attempt fails")
                order.setdefault((e["tenant"], e["stream"]), []).append(e["seq"])

        p = WebhookProcessor(handler, max_buffer=1000)
        work = []
        for t in tenants:
            for q in range(1, per + 1):
                work.append(ev(f"{t}{q}", q, tenant=t))  # same ids across tenants never collide: prefixed, but dedupe is still per tenant
        work += [dict(w) for w in rnd.sample(work, 40)]  # duplicates
        rnd.shuffle(work)
        chunks = [work[k::6] for k in range(6)]

        def run(chunk):
            for w in chunk:
                for _ in range(10):
                    r = p.receive(w)
                    if r != "failed":
                        break

        ts = [threading.Thread(target=run, args=(c,)) for c in chunks]
        [t.start() for t in ts]
        [t.join() for t in ts]
        for _ in range(200):  # drain whatever stays stuck behind first-attempt failures
            if sum(p.flush(t, "s") for t in tenants) == 0 and all(len(order.get((t, "s"), [])) == per for t in tenants):
                break
        for t in tenants:
            self.assertEqual(order[(t, "s")], list(range(1, per + 1)), t)
        self.assertTrue(all(v <= 2 for v in attempts.values()))  # at most: the failed first attempt + the one success

    def test_same_ids_in_different_tenants_race_without_crosstalk(self):
        seen, lock = [], threading.Lock()

        def handler(e):
            with lock:
                seen.append((e["tenant"], e["id"]))

        p = WebhookProcessor(handler)
        res = []

        def run(t):
            for q in range(1, 41):
                res.append((t, p.receive(ev(f"e{q}", q, tenant=t))))

        ts = [threading.Thread(target=run, args=(t,)) for t in ("A", "B", "C", "D")]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(seen), sorted((t, f"e{q}") for t in "ABCD" for q in range(1, 41)))
        self.assertTrue(all(r == "processed" for _, r in res))


if __name__ == "__main__":
    unittest.main()
