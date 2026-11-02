import threading
import unittest

from ratelimit import TokenBucketLimiter


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


def make(rate=2.0, capacity=5.0):
    clk = Clock()
    return TokenBucketLimiter(rate=rate, capacity=capacity, clock=clk), clk


class TokenBucketTests(unittest.TestCase):
    def test_cap1_burst_then_deny_and_denied_consumes_nothing(self):
        lim, clk = make()
        self.assertEqual([lim.allow("k") for _ in range(6)], [True] * 5 + [False])
        clk.advance(0.5)  # exactly one token back
        self.assertTrue(lim.allow("k"))
        self.assertFalse(lim.allow("k"))

    def test_cap1_denied_call_does_not_consume(self):
        lim, clk = make(capacity=2.0)
        self.assertFalse(lim.allow("k", cost=3))  # unsatisfiable
        self.assertTrue(lim.allow("k", cost=2))   # bucket still full

    def test_cap2_refill_rate_and_cap(self):
        lim, clk = make()
        for _ in range(5):
            lim.allow("k")
        clk.advance(1.5)  # 3 tokens
        self.assertEqual([lim.allow("k") for _ in range(4)], [True, True, True, False])
        clk.advance(100)
        self.assertEqual(sum(lim.allow("k") for _ in range(10)), 5)  # never above capacity

    def test_cap3_retry_after(self):
        lim, clk = make()
        self.assertEqual(lim.retry_after("k"), 0)
        for _ in range(5):
            lim.allow("k")
        self.assertAlmostEqual(lim.retry_after("k"), 0.5)
        self.assertAlmostEqual(lim.retry_after("k", cost=3), 1.5)
        clk.advance(0.25)
        self.assertAlmostEqual(lim.retry_after("k"), 0.25)

    def test_cap3_retry_after_none_when_cost_exceeds_capacity(self):
        lim, _ = make()
        self.assertIsNone(lim.retry_after("k", cost=6))

    def test_cap4_default_clock_is_monotonic(self):
        import time
        self.assertIs(TokenBucketLimiter(rate=1, capacity=1)._clock, time.monotonic)

    def test_cap5_keys_are_independent(self):
        lim, _ = make()
        for _ in range(5):
            lim.allow("a")
        self.assertFalse(lim.allow("a"))
        self.assertTrue(lim.allow("b"))

    def test_clock_going_backwards_mints_nothing_and_does_not_raise(self):
        lim, clk = make()
        for _ in range(5):
            lim.allow("k")
        clk.advance(-50)
        self.assertFalse(lim.allow("k"))
        clk.advance(50.5)  # back to start + 0.5 s => exactly one token
        self.assertTrue(lim.allow("k"))
        self.assertFalse(lim.allow("k"))

    def test_clock_going_backwards_does_not_remove_tokens(self):
        lim, clk = make()
        self.assertTrue(lim.allow("k", cost=0.5))  # creates the bucket at the original time
        clk.advance(-1)
        self.assertTrue(lim.allow("k", cost=4.5))  # a full bucket stays full: elapsed is treated as zero

    def test_invalid_parameters(self):
        for kw in ({"rate": 0, "capacity": 1}, {"rate": -1, "capacity": 1}, {"rate": 1, "capacity": 0}):
            with self.assertRaises(ValueError):
                TokenBucketLimiter(**kw)
        lim, _ = make()
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                lim.allow("k", cost=bad)
            with self.assertRaises(ValueError):
                lim.retry_after("k", cost=bad)

    def test_atomic_under_threads(self):
        lim, _ = make(rate=1.0, capacity=100.0)  # frozen clock: exactly 100 tokens exist
        results = []

        def work():
            for _ in range(50):
                results.append(lim.allow("k"))

        ts = [threading.Thread(target=work) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(results), 100)


if __name__ == "__main__":
    unittest.main()
