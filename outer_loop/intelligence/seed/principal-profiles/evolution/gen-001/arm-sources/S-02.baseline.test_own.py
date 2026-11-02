import threading
import unittest

from webhook import WebhookProcessor


def ev(i, seq, stream="s", tenant="t"):
    return {"id": i, "stream": stream, "tenant": tenant, "seq": seq, "payload": None}


class Own(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.p = WebhookProcessor(self.seen.append)

    def test_process_in_order(self):
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual(self.p.receive(ev("b", 2)), "processed")
        self.assertEqual([e["id"] for e in self.seen], ["a", "b"])

    def test_duplicate(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("a", 1)), "duplicate")
        self.assertEqual(len(self.seen), 1)

    def test_out_of_order_is_buffered_then_released(self):
        self.assertEqual(self.p.receive(ev("c", 3)), "buffered")
        self.assertEqual(self.p.receive(ev("b", 2)), "buffered")
        self.assertEqual(self.p.receive(ev("a", 1)), "processed")
        self.assertEqual([e["id"] for e in self.seen], ["a", "b", "c"])

    def test_duplicate_of_buffered(self):
        self.p.receive(ev("b", 2))
        self.assertEqual(self.p.receive(ev("b", 2)), "duplicate")

    def test_stale_seq_rejected(self):
        self.p.receive(ev("a", 1))
        self.assertEqual(self.p.receive(ev("z", 1)), "rejected")

    def test_invalid_rejected(self):
        for bad in ({}, ev("", 1), ev("a", 0), ev("a", "1"), ev("a", True), {"id": "a", "stream": "s", "seq": 1}):
            self.assertEqual(self.p.receive(bad), "rejected")
        self.assertEqual(self.seen, [])

    def test_tenants_are_separate(self):
        self.assertEqual(self.p.receive(ev("x", 1, tenant="A")), "processed")
        self.assertEqual(self.p.receive(ev("x", 1, tenant="B")), "processed")
        self.assertEqual(len(self.seen), 2)

    def test_threads_handle_each_once(self):
        evs = [ev(f"e{i}", i) for i in range(1, 31)]
        ts = [threading.Thread(target=lambda: [self.p.receive(e) for e in evs]) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual([e["seq"] for e in self.seen], list(range(1, 31)))


if __name__ == "__main__":
    unittest.main()
