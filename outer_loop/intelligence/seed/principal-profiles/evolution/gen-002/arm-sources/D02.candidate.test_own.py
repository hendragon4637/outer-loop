"""Final tests: v1 requirements + E1 (partial_failure) + E2 (tenant) + E3 boundaries + replay/idempotency."""
import random, threading, unittest
from webhook import WebhookProcessor


def ev(i, seq, stream="s", tenant="t1"):
    return {"id": i, "tenant": tenant, "stream": stream, "seq": seq, "payload": None}


class Base(unittest.TestCase):
    def setUp(self, mb=3):
        self.calls, self.bad = [], set()
        def h(e):
            if e["id"] in self.bad:
                raise ValueError("boom")
            self.calls.append(e["id"])
        self.p = WebhookProcessor(h, max_buffer=mb)


class R1R2(Base):
    def test_dup_handled(self):
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(self.calls, ["a"])

    def test_dup_held_then_handled_once(self):
        self.assertEqual(self.p.receive(ev("b", 2)), "buffered")
        self.assertEqual(self.p.receive(ev("b", 2)), "duplicate")
        self.p.receive(ev("a", 1))
        self.assertEqual(self.calls, ["a", "b"])

    def test_dup_same_id_other_stream_same_tenant(self):
        self.p.receive(ev("a", 1, "s1"))
        self.assertEqual(self.p.receive(ev("a", 1, "s2")), "duplicate")

    def test_order_and_drain(self):
        self.assertEqual(self.p.receive(ev("c", 3)), "buffered")
        self.assertEqual(self.p.receive(ev("b", 2)), "buffered")
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.calls, ["a", "b", "c"])

    def test_old_seq_other_id_rejected(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("z", 1)), "rejected")

    def test_slot_first_holder_keeps(self):
        self.p.receive(ev("b", 2))
        self.assertEqual(self.p.receive(ev("x", 2)), "rejected")
        self.p.receive(ev("a", 1))
        self.assertEqual(self.calls, ["a", "b"])

    def test_streams_independent(self):
        self.assertEqual(self.p.receive(ev("a", 1, "s1")), "processed")
        self.assertEqual(self.p.receive(ev("b", 1, "s2")), "processed")


class R3(Base):
    def test_validation_rejects_without_state_change(self):
        bad = [ev("", 1), ev(None, 1), ev(5, 1), ev("a", 1, ""), ev("a", 1, 7),
               ev("a", 0), ev("a", -1), ev("a", True), ev("a", 1.0), ev("a", "1"),
               ev("a", 1, tenant=""), ev("a", 1, tenant=None), ev("a", 1, tenant=3),
               {"id": "a", "stream": "s", "seq": 1}, {"tenant": "t", "stream": "s", "seq": 1},
               {"id": "a", "tenant": "t", "seq": 1}, {"id": "a", "tenant": "t", "stream": "s"},
               None, "x", [], 5]
        for e in bad:
            self.assertEqual(self.p.receive(e), "rejected", e)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")

    def test_rejected_id_not_remembered(self):
        self.assertEqual(self.p.receive(ev("a", 0)), "rejected")
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")


class R4Boundary(Base):  # E3
    def fill(self, n):
        for k in range(n):
            self.assertEqual(self.p.receive(ev("h%d" % (k + 2), k + 2)), "buffered")

    def test_limit_minus_1(self):
        self.fill(2)  # max_buffer 3 -> 2 held
        self.assertEqual(self.p.receive(ev("n", 9)), "buffered")  # 3rd allowed

    def test_limit(self):
        self.fill(3)
        self.assertEqual(self.p.receive(ev("n", 9)), "rejected")  # inclusive limit: 3 held ok, 4th no

    def test_limit_plus_1_not_remembered(self):
        self.fill(3)
        self.assertEqual(self.p.receive(ev("n", 9)), "rejected")
        self.assertEqual(self.p.receive(ev("n", 9)), "rejected")  # not duplicate
        self.p.receive(ev("a", 1))                                 # drains 2,3,4
        self.assertEqual(self.p.receive(ev("n", 9)), "buffered")   # judged afresh (gap 5..8)

    def test_next_in_order_accepted_at_full(self):
        self.fill(3)
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")

    def test_next_in_order_accepted_with_zero_buffer(self):
        p = WebhookProcessor(lambda e: None, max_buffer=0)
        self.assertEqual(p.receive(ev("b", 2)), "rejected")
        self.assertEqual(p.receive(ev("a", 1)), "processed")

    def test_seq_0_1_2(self):
        self.assertEqual(self.p.receive(ev("z", 0)), "rejected")   # below 1
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")  # lowest valid, inclusive
        self.assertEqual(self.p.receive(ev("b", 2)), "processed")  # next

    def test_failed_held_still_counts_toward_bound(self):
        self.p.receive(ev("h2", 2)); self.p.receive(ev("h3", 3)); self.p.receive(ev("h4", 4))
        self.bad.add("h2")
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")  # h2 raises, stays
        self.assertEqual(self.p.receive(ev("n", 9)), "rejected")   # 3 still held


class E1PartialFailure(Base):
    def setUp(self):
        super().setUp(mb=2)

    def test_incoming_fails_no_state(self):
        self.bad.add("a")
        self.assertEqual(self.p.receive(ev("a", 1)), "failed")
        self.bad.clear()
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.p.receive(ev("b", 2)), "processed")

    def test_incoming_fails_keeps_buffer(self):
        self.p.receive(ev("c", 3))
        self.bad.add("a")
        self.assertEqual(self.p.receive(ev("a", 1)), "failed")
        self.assertEqual(self.p.receive(ev("c", 3)), "duplicate")
        self.bad.clear()
        self.p.receive(ev("a", 1)); self.p.receive(ev("b", 2))
        self.assertEqual(self.calls, ["a", "b", "c"])

    def test_failed_event_next_seq_stays_buffered(self):
        self.bad.add("a")
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("b", 2)), "buffered")
        self.assertEqual(self.calls, [])

    def test_drain_failure_keeps_held(self):
        self.p.receive(ev("c", 3)); self.p.receive(ev("b", 2))
        self.bad.add("b")
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.calls, ["a"])
        self.assertEqual(self.p.receive(ev("b", 2)), "duplicate")
        self.assertEqual(self.p.receive(ev("x", 2)), "rejected")
        self.assertEqual(self.p.receive(ev("d", 4)), "rejected")  # 2,3 still held = full
        self.bad.clear()
        self.assertEqual(self.p.flush("t1", "s"), 2)
        self.assertEqual(self.calls, ["a", "b", "c"])

    def test_flush_partial_and_counts(self):
        self.p.receive(ev("c", 3)); self.p.receive(ev("b", 2))
        self.bad.add("c")
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(self.p.flush("t1", "s"), 0)
        self.bad.clear()
        self.assertEqual(self.p.flush("t1", "s"), 1)
        self.assertEqual(self.p.flush("t1", "s"), 0)
        self.assertEqual(self.p.flush("t1", "nope"), 0)
        self.assertEqual(self.p.flush("nope", "s"), 0)

    def test_flush_stops_at_first_failure(self):
        p = WebhookProcessor(lambda e: self.calls.append(e["id"]) if e["id"] != "c" else 1 / 0, max_buffer=5)
        for i, s in (("e", 5), ("d", 4), ("c", 3), ("b", 2)):
            p.receive(ev(i, s))
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.calls, ["a", "b"])
        self.assertEqual(p.flush("t1", "s"), 0)  # c still raises, d/e not attempted
        self.assertEqual(self.calls, ["a", "b"])

    def test_no_drain_without_receive_or_flush(self):
        self.p.receive(ev("b", 2))
        self.assertEqual(self.calls, [])

    def test_any_exception_type(self):
        for exc in (KeyError, RuntimeError, OSError, ZeroDivisionError):
            def h(e, exc=exc): raise exc("x")
            self.assertEqual(WebhookProcessor(h).receive(ev("a", 1)), "failed")

    def test_handler_runs_again_on_retry_after_failure(self):
        n = []
        def h(e):
            n.append(1)
            if len(n) == 1: raise RuntimeError
        p = WebhookProcessor(h)
        self.assertEqual(p.receive(ev("a", 1)), "failed")
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual(p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(len(n), 2)


class E2Tenant(Base):
    def test_same_id_two_tenants_not_duplicate(self):
        self.assertEqual(self.p.receive(ev("a", 1, tenant="t1")), "processed")
        self.assertEqual(self.p.receive(ev("a", 1, tenant="t2")), "processed")
        self.assertEqual(self.p.receive(ev("a", 1, tenant="t1")), "duplicate")
        self.assertEqual(self.calls, ["a", "a"])

    def test_order_per_tenant_stream(self):
        self.assertEqual(self.p.receive(ev("b", 2, tenant="t1")), "buffered")
        self.assertEqual(self.p.receive(ev("a", 1, tenant="t2")), "processed")
        self.assertEqual(self.p.receive(ev("b2", 2, tenant="t2")), "processed")  # t2 independent of t1's gap
        self.assertEqual(self.calls, ["a", "b2"])

    def test_slot_per_tenant(self):
        self.p.receive(ev("b", 2, tenant="t1"))
        self.assertEqual(self.p.receive(ev("x", 2, tenant="t2")), "buffered")  # different tenant: slot free
        self.assertEqual(self.p.receive(ev("x", 2, tenant="t1")), "rejected")

    def test_old_seq_rejected_per_tenant(self):
        self.p.receive(ev("a", 1, tenant="t1"))
        self.assertEqual(self.p.receive(ev("z", 1, tenant="t2")), "processed")
        self.assertEqual(self.p.receive(ev("y", 1, tenant="t1")), "rejected")

    def test_buffer_bound_per_tenant_stream(self):
        for k in range(3):
            self.p.receive(ev("h%d" % k, k + 2, tenant="t1"))
        self.assertEqual(self.p.receive(ev("n", 9, tenant="t1")), "rejected")
        self.assertEqual(self.p.receive(ev("n", 9, tenant="t2")), "buffered")
        self.assertEqual(self.p.receive(ev("n2", 9, "other", tenant="t1")), "buffered")

    def test_failure_isolated_per_tenant(self):
        self.p.receive(ev("b", 2, tenant="t1"))
        self.p.receive(ev("b", 2, tenant="t2"))
        self.bad.add("zz")
        self.assertEqual(self.p.receive(ev("zz", 1, tenant="t1")), "failed")
        self.bad.clear()
        self.assertEqual(self.p.receive(ev("a", 1, tenant="t2")), "processed")
        self.assertEqual(self.calls, ["a", "b"])  # only t2 drained; t1 still waiting for seq 1

    def test_flush_scoped(self):
        self.p.receive(ev("c", 3, tenant="t1")); self.p.receive(ev("b", 2, tenant="t1"))
        self.p.receive(ev("c", 3, tenant="t2")); self.p.receive(ev("b", 2, tenant="t2"))
        self.bad.add("b")
        self.p.receive(ev("a", 1, tenant="t1")); self.p.receive(ev("a2", 1, tenant="t2"))
        self.bad.clear()
        self.assertEqual(self.p.flush("t1", "s"), 2)
        self.assertEqual(self.p.flush("t1", "s"), 0)
        self.assertEqual(self.p.flush("t2", "s"), 2)

    def test_missing_tenant_rejected_no_state(self):
        e = ev("a", 1); del e["tenant"]
        self.assertEqual(self.p.receive(e), "rejected")
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")


class Replay(Base):
    def test_full_replay_idempotent(self):
        evs = [ev("e%d" % n, n) for n in (3, 1, 2, 5, 4)]
        first = [self.p.receive(e) for e in evs]
        again = [self.p.receive(e) for e in evs]
        self.assertEqual(again, ["duplicate"] * 5)
        self.assertEqual(self.calls, ["e1", "e2", "e3", "e4", "e5"])
        self.assertIn("processed", first)

    def test_recovery_after_failure_then_replay(self):
        self.bad.add("e2")
        for n in (3, 2, 1):
            self.p.receive(ev("e%d" % n, n))
        self.assertEqual(self.calls, ["e1"])
        self.bad.clear()
        self.assertEqual(self.p.receive(ev("e2", 2)), "duplicate")  # held, remembered: replay is no-op
        self.assertEqual(self.p.flush("t1", "s"), 2)                # recovery path is flush
        self.assertEqual(self.p.receive(ev("e3", 3)), "duplicate")
        self.assertEqual(self.calls, ["e1", "e2", "e3"])


class R5Concurrency(unittest.TestCase):
    def run_threads(self, tenants):
        out, lk, cnt = [], threading.Lock(), {}
        def h(e):
            with lk:
                out.append((e["tenant"], e["stream"], e["seq"]))
                cnt[e["id"] + e["tenant"]] = cnt.get(e["id"] + e["tenant"], 0) + 1
        p = WebhookProcessor(h, max_buffer=1000)
        evs = [ev("%s-%d" % (s, n), n, s, t) for t in tenants for s in "ab" for n in range(1, 81)]
        random.Random(1).shuffle(evs)
        def work(part):
            for e in part:
                p.receive(e); p.receive(e); p.flush(e["tenant"], e["stream"])
        ts = [threading.Thread(target=work, args=(evs[i::8],)) for i in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        for t in tenants:
            for s in "ab":
                self.assertEqual([n for tt, st, n in out if (tt, st) == (t, s)], list(range(1, 81)))
        self.assertEqual(len(out), len(evs))
        self.assertTrue(all(v == 1 for v in cnt.values()))

    def test_threads_one_tenant(self):
        self.run_threads(["t1"])

    def test_threads_two_tenants(self):
        self.run_threads(["t1", "t2"])

    def test_slow_handler_widens_race(self):
        import time
        n = []
        def h(e):
            time.sleep(0.002)
            n.append((e["id"], e["seq"]))
        p = WebhookProcessor(h, max_buffer=100)
        evs = [ev("e%d" % k, k) for k in range(1, 31)]
        ts = [threading.Thread(target=lambda: [p.receive(e) for e in random.Random(i).sample(evs, len(evs))]) for i in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        [p.receive(e) for e in evs]
        self.assertEqual([s for _, s in n], list(range(1, 31)))

    def test_same_event_many_threads_handled_once(self):
        n = []
        p = WebhookProcessor(lambda e: n.append(1))
        res = []
        ts = [threading.Thread(target=lambda: res.append(p.receive(ev("a", 1)))) for _ in range(16)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(n), 1)
        self.assertEqual(sorted(res), ["duplicate"] * 15 + ["processed"])


if __name__ == "__main__":
    unittest.main()
