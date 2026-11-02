import threading
import unittest

from webhook import WebhookProcessor


def ev(i, seq, stream="s", tenant="t1", **kw):
    e = {"id": i, "stream": stream, "tenant": tenant, "seq": seq, "payload": None}
    e.update(kw)
    return e


class Own(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.p = WebhookProcessor(self.seen.append)

    # R1 dedupe
    def test_r1_retry_of_handled_event_is_duplicate_and_handler_not_called_again(self):
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(len(self.seen), 1)

    def test_r1_retry_of_buffered_event_is_duplicate(self):
        self.assertEqual(self.p.receive(ev("b", 2)), "buffered")
        self.assertEqual(self.p.receive(ev("b", 2)), "duplicate")
        self.p.receive(ev("a", 1))
        self.assertEqual([e["id"] for e in self.seen], ["a", "b"])

    def test_r1_distinct_ids_are_not_duplicates(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("b", 2)), "processed")

    # R2 ordering
    def test_r2_gap_fill_releases_held_events_in_order_in_one_call(self):
        self.assertEqual(self.p.receive(ev("e3", 3)), "buffered")
        self.assertEqual(self.p.receive(ev("e2", 2)), "buffered")
        self.assertEqual(self.seen, [])
        self.assertEqual(self.p.receive(ev("e1", 1)), "processed")
        self.assertEqual([e["id"] for e in self.seen], ["e1", "e2", "e3"])

    def test_r2_first_event_ahead_of_seq_one_is_buffered(self):
        self.assertEqual(self.p.receive(ev("x", 2)), "buffered")
        self.assertEqual(self.seen, [])

    def test_r2_already_handled_seq_with_new_id_is_rejected(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("other", 1)), "rejected")
        self.assertEqual(len(self.seen), 1)

    def test_r2_streams_are_independent(self):
        self.p.receive(ev("a", 1, stream="s1"))
        self.assertEqual(self.p.receive(ev("b", 1, stream="s2")), "processed")
        self.assertEqual(self.p.receive(ev("c", 2, stream="s1")), "processed")

    # R3 validation
    def test_r3_invalid_events_rejected_and_state_unchanged(self):
        bad = [{}, None, ev("", 1), ev("a", 1, stream=""), ev(5, 1), ev("a", 0), ev("a", -2), ev("a", "1"), ev("a", True), ev("a", 1.0), ev("a", 1, stream=7)]
        for b in bad:
            self.assertEqual(self.p.receive(b), "rejected", b)
        self.assertEqual(self.seen, [])
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")

    # E1 late change: tenant scope (touches R1, R2, R3)
    def test_e1_r1_same_id_in_two_tenants_is_two_events(self):
        self.assertEqual(self.p.receive(ev("same", 1, tenant="A")), "processed")
        self.assertEqual(self.p.receive(ev("same", 1, tenant="B")), "processed")
        self.assertEqual(self.p.receive(ev("same", 1, tenant="A")), "duplicate")
        self.assertEqual(len(self.seen), 2)

    def test_e1_r2_ordering_is_per_tenant_and_stream(self):
        self.assertEqual(self.p.receive(ev("a2", 2, tenant="A")), "buffered")
        self.assertEqual(self.p.receive(ev("b1", 1, tenant="B")), "processed")
        self.assertEqual(self.p.receive(ev("a1", 1, tenant="A")), "processed")
        self.assertEqual([e["id"] for e in self.seen], ["b1", "a1", "a2"])

    def test_e1_r3_missing_or_invalid_tenant_rejected(self):
        for t in (None, "", 3):
            self.assertEqual(self.p.receive(ev("a", 1, tenant=t)), "rejected")
        e = ev("a", 1)
        del e["tenant"]
        self.assertEqual(self.p.receive(e), "rejected")
        self.assertEqual(self.seen, [])

    # R4 concurrency
    def test_r4_threads_with_duplicates_handle_each_event_once_in_order(self):
        evs = [ev(f"e{i}", i) for i in range(1, 41)]
        ts = [threading.Thread(target=lambda: [self.p.receive(e) for e in reversed(evs)]) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual([e["seq"] for e in self.seen], list(range(1, 41)))


if __name__ == "__main__":
    unittest.main()
