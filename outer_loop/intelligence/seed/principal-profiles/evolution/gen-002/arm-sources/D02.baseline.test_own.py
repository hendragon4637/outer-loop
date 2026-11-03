import threading
import unittest

from webhook import WebhookProcessor


def ev(i, s, t="T", st="a", p=None):
    return {"id": i, "tenant": t, "stream": st, "seq": s, "payload": p}


class Base(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.fail = set()  # ids that raise

        def h(e):
            if e["id"] in self.fail:
                raise RuntimeError("boom " + e["id"])
            self.calls.append(e["id"])
        self.h = h
        self.p = WebhookProcessor(h, max_buffer=3)


class TestDedupeOrder(Base):
    def test_in_order_and_duplicate(self):
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(self.calls, ["a"])

    def test_buffer_then_drain_in_same_call(self):
        self.assertEqual(self.p.receive(ev("c", 3)), "buffered")
        self.assertEqual(self.p.receive(ev("b", 2)), "buffered")
        self.assertEqual(self.p.receive(ev("c", 3)), "duplicate")  # held id remembered
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.calls, ["a", "b", "c"])

    def test_handled_seq_other_id_rejected(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("x", 1)), "rejected")
        self.assertEqual(self.p.receive(ev("x", 1)), "rejected")  # not remembered

    def test_held_slot_other_id_rejected_first_holder_keeps(self):
        self.p.receive(ev("b", 2))
        self.assertEqual(self.p.receive(ev("x", 2)), "rejected")
        self.p.receive(ev("a", 1))
        self.assertEqual(self.calls, ["a", "b"])

    def test_dup_id_different_seq_is_duplicate(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("a", 5)), "duplicate")

    def test_streams_independent(self):
        self.assertEqual(self.p.receive(ev("a", 1, st="s1")), "processed")
        self.assertEqual(self.p.receive(ev("b", 1, st="s2")), "processed")


class TestValidation(Base):
    def test_bad_events_rejected_no_state(self):
        bad = [
            None, [], "x",
            {"stream": "a", "tenant": "T", "seq": 1},
            ev("", 1), ev(1, 1), ev(None, 1),
            ev("i", 1, st=""), ev("i", 1, st=5),
            ev("i", 0), ev("i", -1), ev("i", True), ev("i", 1.0), ev("i", "1"),
            ev("i", 1, t=""), ev("i", 1, t=None), ev("i", 1, t=7),
        ]
        for b in bad:
            self.assertEqual(self.p.receive(b), "rejected", b)
        e = {"id": "i", "stream": "a", "seq": 1}  # no tenant
        self.assertEqual(self.p.receive(e), "rejected")
        self.assertEqual(self.calls, [])
        # state untouched: id "i" and seq 1 still usable
        self.assertEqual(self.p.receive(ev("i", 1)), "processed")


class TestBoundaries(Base):
    """E3: max_buffer=3; held at limit-1, limit, limit+1; seq 0,1,2."""

    def test_seq_0_1_2(self):
        self.assertEqual(self.p.receive(ev("z", 0)), "rejected")
        self.assertEqual(self.p.receive(ev("b", 2)), "buffered")   # 2 is ahead of 1
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")  # 1 is first
        self.assertEqual(self.calls, ["a", "b"])

    def test_buffer_limit_minus1_limit_plus1(self):
        self.assertEqual(self.p.receive(ev("e2", 2)), "buffered")   # held 1 (<limit-1+...)
        self.assertEqual(self.p.receive(ev("e3", 3)), "buffered")   # held 2 = limit-1 -> ok
        self.assertEqual(self.p.receive(ev("e4", 4)), "buffered")   # held 3 = limit -> ok (inclusive)
        self.assertEqual(self.p.receive(ev("e5", 5)), "rejected")   # would be 4 = limit+1
        self.assertEqual(self.p.receive(ev("e5", 5)), "rejected")   # not remembered, judged afresh
        self.assertEqual(self.p.receive(ev("e1", 1)), "processed")  # next in order never rejected
        self.assertEqual(self.calls, ["e1", "e2", "e3", "e4"])
        self.assertEqual(self.p.receive(ev("e5", 5)), "processed")  # retry now fine

    def test_next_in_order_not_rejected_when_buffer_full(self):
        for i in (2, 3, 4):
            self.p.receive(ev("e%d" % i, i))
        self.assertEqual(self.p.receive(ev("e1", 1)), "processed")

    def test_zero_buffer(self):
        p = WebhookProcessor(self.h, max_buffer=0)
        self.assertEqual(p.receive(ev("b", 2)), "rejected")
        self.assertEqual(p.receive(ev("a", 1)), "processed")

    def test_buffer_bound_counts_failed_held_event(self):
        self.fail.add("e2")
        for i in (2, 3, 4):
            self.p.receive(ev("e%d" % i, i))
        self.assertEqual(self.p.receive(ev("e1", 1)), "processed")
        # e2,e3,e4 still held (drain stopped at e2): bound still full
        self.assertEqual(self.p.receive(ev("e6", 6)), "rejected")


class TestFailure(Base):
    def test_incoming_failure_changes_no_state(self):
        self.fail.add("a")
        self.assertEqual(self.p.receive(ev("a", 1)), "failed")
        self.assertEqual(self.p.receive(ev("a", 1)), "failed")   # still not remembered
        self.fail.clear()
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")  # fresh retry
        self.assertEqual(self.calls, ["a"])
        self.assertEqual(self.p.receive(ev("a", 1)), "duplicate")

    def test_failed_incoming_keeps_buffer(self):
        self.p.receive(ev("b", 2))
        self.fail.add("a")
        self.assertEqual(self.p.receive(ev("a", 1)), "failed")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.p.receive(ev("b", 2)), "duplicate")  # still held
        self.fail.clear()
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.calls, ["a", "b"])

    def test_drain_failure_incoming_still_processed(self):
        self.fail.add("c")
        self.p.receive(ev("b", 2))
        self.p.receive(ev("c", 3))
        self.p.receive(ev("d", 4))
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.calls, ["a", "b"])
        # c stays held, remembered, slot occupied; d stays held
        self.assertEqual(self.p.receive(ev("c", 3)), "duplicate")
        self.assertEqual(self.p.receive(ev("x", 3)), "rejected")
        self.assertEqual(self.p.receive(ev("d", 4)), "duplicate")

    def test_slot_at_next_seq_held_after_failed_drain(self):
        self.fail.add("b")
        self.p.receive(ev("b", 2))
        self.p.receive(ev("a", 1))                  # b fails while draining
        self.assertEqual(self.p.receive(ev("x", 2)), "rejected")  # b holds slot 2
        self.assertEqual(self.p.receive(ev("b", 2)), "duplicate")

    def test_flush_recovers_and_counts(self):
        self.fail.add("c")
        for i, n in ((2, "b"), (3, "c"), (4, "d")):
            self.p.receive(ev(n, i))
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.flush("T", "a"), 0)  # c still fails
        self.assertEqual(self.calls, ["a", "b"])
        self.fail.clear()
        self.assertEqual(self.p.flush("T", "a"), 2)  # c, d
        self.assertEqual(self.calls, ["a", "b", "c", "d"])
        self.assertEqual(self.p.flush("T", "a"), 0)  # idempotent
        self.assertEqual(self.p.receive(ev("e", 5)), "processed")

    def test_flush_stops_at_first_failure_partial_count(self):
        self.p.receive(ev("b", 2))
        self.p.receive(ev("c", 3))
        self.p.receive(ev("d", 4))
        self.fail.add("a")
        self.assertEqual(self.p.receive(ev("a", 1)), "failed")
        self.fail = {"d"}
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")  # drains b, c; d fails
        self.assertEqual(self.calls, ["a", "b", "c"])
        self.fail.clear()
        self.assertEqual(self.p.flush("T", "a"), 1)

    def test_flush_unknown_and_invalid(self):
        self.assertEqual(self.p.flush("T", "nope"), 0)
        self.assertEqual(self.p.flush("nope", "a"), 0)
        self.assertEqual(self.p.flush(None, 3), 0)
        self.assertEqual(self.p.flush("T", "nope"), 0)
        self.assertEqual(self.p.receive(ev("a", 1, st="nope")), "processed")  # no ghost state

    def test_base_exception_not_swallowed(self):
        def h(e):
            raise KeyboardInterrupt
        p = WebhookProcessor(h)
        with self.assertRaises(KeyboardInterrupt):
            p.receive(ev("a", 1))

    def test_replay_whole_stream_after_failures(self):
        events = [ev("e%d" % i, i) for i in range(1, 6)]
        self.fail.add("e3")
        res1 = [self.p.receive(e) for e in reversed(events)]
        self.fail.clear()
        # replay all
        res2 = [self.p.receive(e) for e in events]
        self.p.flush("T", "a")
        self.assertEqual(self.calls, ["e1", "e2", "e3", "e4", "e5"])
        self.assertEqual(len(set(self.calls)), 5)
        self.assertTrue(res1 and res2)
        res3 = [self.p.receive(e) for e in events]
        self.assertEqual(res3, ["duplicate"] * 5)
        self.assertEqual(len(self.calls), 5)


class TestTenant(Base):
    def test_dedupe_per_tenant(self):
        self.assertEqual(self.p.receive(ev("a", 1, t="T1")), "processed")
        self.assertEqual(self.p.receive(ev("a", 1, t="T2")), "processed")
        self.assertEqual(self.p.receive(ev("a", 1, t="T1")), "duplicate")
        self.assertEqual(len(self.calls), 2)

    def test_order_slot_per_tenant_stream(self):
        self.p.receive(ev("b", 2, t="T1"))
        self.assertEqual(self.p.receive(ev("x", 2, t="T2")), "buffered")  # other tenant, own slot
        self.assertEqual(self.p.receive(ev("y", 2, t="T1")), "rejected")
        self.p.receive(ev("a", 1, t="T2"))
        self.assertEqual(self.calls, ["a", "x"])  # T1 still waiting for seq 1

    def test_buffer_bound_per_tenant_stream(self):
        for i in (2, 3, 4):
            self.p.receive(ev("e%d" % i, i, t="T1"))
        self.assertEqual(self.p.receive(ev("e5", 5, t="T1")), "rejected")
        self.assertEqual(self.p.receive(ev("e5", 5, t="T2")), "buffered")
        self.assertEqual(self.p.receive(ev("e5", 5, t="T1", st="other")), "buffered")

    def test_failure_isolated_per_tenant(self):
        self.fail.add("a")
        self.assertEqual(self.p.receive(ev("a", 1, t="T1")), "failed")
        self.assertEqual(self.p.receive(ev("b", 1, t="T2")), "processed")
        self.assertEqual(self.p.receive(ev("c", 2, t="T1")), "buffered")
        self.fail.clear()
        self.assertEqual(self.p.flush("T2", "a"), 0)  # flush is per tenant
        self.assertEqual(self.p.flush("T1", "a"), 0)  # next still 1 for T1
        self.assertEqual(self.p.receive(ev("a", 1, t="T1")), "processed")
        self.assertEqual(self.calls, ["b", "a", "c"])

    def test_same_id_across_streams_same_tenant_is_duplicate(self):
        self.p.receive(ev("a", 1, st="s1"))
        self.assertEqual(self.p.receive(ev("a", 1, st="s2")), "duplicate")


class TestConcurrency(unittest.TestCase):
    def test_threads_same_events_exactly_once_in_order(self):
        calls = []
        p = WebhookProcessor(lambda e: calls.append((e["tenant"], e["stream"], e["seq"])),
                             max_buffer=1000)
        n = 200
        events = [ev("e%d" % i, i) for i in range(1, n + 1)]
        results = []
        rl = threading.Lock()

        def worker(order):
            for e in order:
                r = p.receive(e)
                with rl:
                    results.append(r)
        import random
        orders = []
        for k in range(8):
            o = events[:]
            random.Random(k).shuffle(o)
            orders.append(o)
        ts = [threading.Thread(target=worker, args=(o,)) for o in orders]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(calls, [("T", "a", i) for i in range(1, n + 1)])
        self.assertEqual(results.count("processed") + results.count("buffered")
                         + results.count("duplicate"), 8 * n)
        self.assertEqual(results.count("rejected"), 0)

    def test_concurrent_flush_and_receive_with_flaky_handler(self):
        state = {"n": 0}
        calls = []
        lk = threading.Lock()

        def h(e):
            with lk:
                state["n"] += 1
                if state["n"] % 3 == 0:
                    raise RuntimeError("flaky")
                calls.append(e["seq"])
        p = WebhookProcessor(h, max_buffer=1000)
        n = 100
        events = [ev("e%d" % i, i) for i in range(1, n + 1)]

        def recv():
            for _ in range(30):
                for e in events:
                    p.receive(e)

        def fl():
            for _ in range(500):
                p.flush("T", "a")
        ts = [threading.Thread(target=recv) for _ in range(4)] + [threading.Thread(target=fl)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        # drive to completion
        for _ in range(500):
            for e in events:
                p.receive(e)
            p.flush("T", "a")
            if len(calls) == n:
                break
        self.assertEqual(calls, list(range(1, n + 1)))


if __name__ == "__main__":
    unittest.main()
