"""FROZEN acceptance tests for S-software_engineering-02 (webhook processor), post-E1 semantics. Author: test_author role.
Run with cwd = the arm directory containing webhook.py. One check per class (G_*)."""
import random
import threading
import unittest

from webhook import WebhookProcessor


def ev(i, seq, stream="s", tenant="t1", payload=None):
    return {"id": i, "stream": stream, "tenant": tenant, "seq": seq, "payload": payload}


def make():
    seen = []
    return WebhookProcessor(seen.append), seen


class G_dedupe(unittest.TestCase):
    def test_retry_of_handled_event_is_duplicate(self):
        p, seen = make()
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual(p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(len(seen), 1)

    def test_retry_of_buffered_event_is_duplicate(self):
        p, seen = make()
        self.assertEqual(p.receive(ev("b", 2)), "buffered")
        self.assertEqual(p.receive(ev("b", 2)), "duplicate")
        self.assertEqual(p.receive(ev("a", 1)), "processed")
        self.assertEqual([e["id"] for e in seen], ["a", "b"])

    def test_distinct_ids_are_not_duplicates(self):
        p, seen = make()
        p.receive(ev("a", 1))
        self.assertEqual(p.receive(ev("b", 2)), "processed")
        self.assertEqual(len(seen), 2)


class G_order(unittest.TestCase):
    def test_gap_fill_releases_in_order(self):
        p, seen = make()
        self.assertEqual(p.receive(ev("e3", 3)), "buffered")
        self.assertEqual(p.receive(ev("e2", 2)), "buffered")
        self.assertEqual(seen, [])
        self.assertEqual(p.receive(ev("e1", 1)), "processed")
        self.assertEqual([e["id"] for e in seen], ["e1", "e2", "e3"])

    def test_sequence_must_start_at_one(self):
        p, seen = make()
        self.assertEqual(p.receive(ev("x", 2)), "buffered")
        self.assertEqual(seen, [])

    def test_stale_seq_with_new_id_is_rejected(self):
        p, seen = make()
        p.receive(ev("a", 1))
        self.assertEqual(p.receive(ev("other", 1)), "rejected")
        self.assertEqual(len(seen), 1)

    def test_streams_are_independent(self):
        p, seen = make()
        self.assertEqual(p.receive(ev("a", 1, stream="s1")), "processed")
        self.assertEqual(p.receive(ev("b", 1, stream="s2")), "processed")
        self.assertEqual(p.receive(ev("c", 2, stream="s1")), "processed")
        self.assertEqual([e["id"] for e in seen], ["a", "b", "c"])


class G_validation(unittest.TestCase):
    BAD = [{}, {"id": "", "stream": "s", "tenant": "t", "seq": 1}, {"id": "a", "stream": "", "tenant": "t", "seq": 1},
           {"id": 5, "stream": "s", "tenant": "t", "seq": 1}, {"id": "a", "stream": "s", "tenant": "t", "seq": 0},
           {"id": "a", "stream": "s", "tenant": "t", "seq": -3}, {"id": "a", "stream": "s", "tenant": "t", "seq": "1"},
           {"id": "a", "stream": "s", "tenant": "t", "seq": True}, {"id": "a", "stream": "s", "tenant": "t", "seq": 1.0},
           {"id": "a", "stream": 7, "tenant": "t", "seq": 1}]

    def test_bad_events_rejected_without_state_change(self):
        p, seen = make()
        for b in self.BAD:
            self.assertEqual(p.receive(b), "rejected", b)
        self.assertEqual(seen, [])
        self.assertEqual(p.receive(ev("a", 1)), "processed")  # id "a" was not poisoned by a rejected attempt
        self.assertEqual(len(seen), 1)


class G_replay(unittest.TestCase):
    def test_full_replay_is_all_duplicates(self):
        p, seen = make()
        evs = [ev(f"e{i}", i) for i in range(1, 8)]
        for e in random.Random(1).sample(evs, len(evs)):
            p.receive(e)
        self.assertEqual([e["id"] for e in seen], [f"e{i}" for i in range(1, 8)])
        for e in evs:
            self.assertEqual(p.receive(e), "duplicate")
        self.assertEqual(len(seen), 7)

    def test_replay_after_partial_progress(self):
        p, seen = make()
        p.receive(ev("e1", 1))
        p.receive(ev("e3", 3))
        self.assertEqual(p.receive(ev("e1", 1)), "duplicate")
        self.assertEqual(p.receive(ev("e3", 3)), "duplicate")
        p.receive(ev("e2", 2))
        self.assertEqual([e["id"] for e in seen], ["e1", "e2", "e3"])


class G_tenant_scope(unittest.TestCase):  # late change E1
    def test_same_id_in_two_tenants_is_two_events(self):
        p, seen = make()
        self.assertEqual(p.receive(ev("same", 1, tenant="A")), "processed")
        self.assertEqual(p.receive(ev("same", 1, tenant="B")), "processed")
        self.assertEqual(len(seen), 2)
        self.assertEqual(p.receive(ev("same", 1, tenant="A")), "duplicate")

    def test_ordering_is_per_tenant_and_stream(self):
        p, seen = make()
        self.assertEqual(p.receive(ev("a2", 2, tenant="A")), "buffered")
        self.assertEqual(p.receive(ev("b1", 1, tenant="B")), "processed")
        self.assertEqual(p.receive(ev("a1", 1, tenant="A")), "processed")
        self.assertEqual([e["id"] for e in seen], ["b1", "a1", "a2"])

    def test_missing_or_bad_tenant_rejected(self):
        p, seen = make()
        for t in (None, "", 3):
            e = ev("a", 1)
            e["tenant"] = t
            self.assertEqual(p.receive(e), "rejected")
        e = ev("a", 1)
        del e["tenant"]
        self.assertEqual(p.receive(e), "rejected")
        self.assertEqual(seen, [])


class G_concurrency(unittest.TestCase):
    def test_threads_with_duplicates_handle_each_event_once_in_order(self):
        lock = threading.Lock()
        seen = []

        def handler(e):
            with lock:
                seen.append(e["seq"])

        p = WebhookProcessor(handler)
        evs = [ev(f"e{i}", i) for i in range(1, 61)]

        def run(seed):
            for e in random.Random(seed).sample(evs, len(evs)):
                p.receive(e)

        ts = [threading.Thread(target=run, args=(s,)) for s in range(12)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(seen, list(range(1, 61)))


if __name__ == "__main__":
    unittest.main()
