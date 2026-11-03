"""Own tests for ratelimit.py. Run: python3 -m unittest test_own

All time values are dyadic fractions (0.25, 0.5, ...) so float arithmetic is exact
and boundary assertions can use equality.
"""
import math
import threading
import unittest

from ratelimit import RateLimiter


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt


def mk(rate=1, burst=4, **kw):
    c = Clock()
    return c, RateLimiter(rate, burst, clock=c, **kw)


class R1TokenBucket(unittest.TestCase):
    def test_starts_full_and_denies_with_retry_after(self):
        c, rl = mk(rate=2, burst=3)
        for _ in range(3):
            self.assertEqual(rl.allow("a"), (True, 0.0))
        self.assertEqual(rl.allow("a"), (False, 0.5))

    def test_refill_continuous(self):
        c, rl = mk(rate=2, burst=3)
        for _ in range(3):
            rl.allow("a")
        c.advance(0.25)
        self.assertEqual(rl.allow("a"), (False, 0.25))  # 0.5 tokens, denial costs nothing
        c.advance(0.25)
        self.assertEqual(rl.allow("a"), (True, 0.0))  # exactly 1.0 tokens == cost

    def test_cap_at_burst(self):
        c, rl = mk(rate=1, burst=3)
        for _ in range(3):
            rl.allow("a")
        c.advance(10_000)
        res = [rl.allow("a")[0] for _ in range(5)]
        self.assertEqual(res, [True, True, True, False, False])

    def test_denied_call_consumes_nothing(self):
        c, rl = mk(rate=1, burst=1)
        rl.allow("a")
        c.advance(0.5)
        for _ in range(10):
            self.assertEqual(rl.allow("a"), (False, 0.5))
        c.advance(0.5)
        self.assertEqual(rl.allow("a"), (True, 0.0))

    def test_cost_greater_than_one_and_fractional(self):
        c, rl = mk(rate=1, burst=4)
        self.assertEqual(rl.allow("a", cost=2.5), (True, 0.0))
        self.assertEqual(rl.allow("a", cost=2), (False, 0.5))
        self.assertEqual(rl.allow("a", cost=1.5), (True, 0.0))
        self.assertEqual(rl.allow("a", cost=0.25), (False, 0.25))

    def test_clock_backwards_is_no_time_passing(self):
        c, rl = mk(rate=1, burst=1)
        rl.allow("a")
        c.advance(-50)
        self.assertEqual(rl.allow("a"), (False, 1.0))
        # Reference stayed at the old high mark: only 0.5s of refill by now.
        c.t = 1000.5
        self.assertEqual(rl.allow("a"), (False, 0.5))
        c.t = 1001.0
        self.assertEqual(rl.allow("a"), (True, 0.0))

    def test_clock_backwards_does_not_grant_tokens_or_lose_them(self):
        c, rl = mk(rate=1, burst=4)
        rl.allow("a", cost=4)
        c.t = 0.0
        self.assertFalse(rl.allow("a")[0])
        c.t = 1002.0  # 2s after the real last reading
        self.assertEqual(rl.allow("a", cost=2), (True, 0.0))
        self.assertFalse(rl.allow("a")[0])

    def test_boundary_tokens_cost_minus_epsilon_equal_plus(self):
        c, rl = mk(rate=1, burst=4)
        rl.allow("a", cost=4)
        c.advance(0.75)
        self.assertEqual(rl.allow("a"), (False, 0.25))  # limit-1 step
        c.advance(0.25)
        self.assertEqual(rl.allow("a"), (True, 0.0))  # limit: exactly equal
        c.advance(1.25)
        self.assertEqual(rl.allow("a"), (True, 0.0))  # limit+: 1.25 tokens
        self.assertEqual(rl.allow("a"), (False, 0.75))


class R2Cost(unittest.TestCase):
    def test_invalid_cost_raises_and_changes_nothing(self):
        for bad in (0, -1, -0.5, 0.0, math.nan, math.inf, -math.inf, True, False,
                    "1", None, [1], 1 + 0j):
            with self.subTest(bad=bad):
                c, rl = mk(rate=1, burst=2, strikes=1, penalty_seconds=100)
                with self.assertRaises(ValueError):
                    rl.allow("a", cost=bad)
                self.assertEqual(rl._state, {})  # not even a bucket created
                self.assertEqual(rl.allow("a", cost=2), (True, 0.0))  # full, no penalty

    def test_cost_equal_burst_allowed_above_never(self):
        c, rl = mk(rate=1, burst=2)
        self.assertEqual(rl.allow("a", cost=2), (True, 0.0))
        c.advance(1_000)
        self.assertEqual(rl.allow("a", cost=2), (True, 0.0))  # refilled to burst
        c.advance(1_000)
        self.assertEqual(rl.allow("a", cost=2.0000001), (False, math.inf))
        self.assertEqual(rl.allow("a", cost=3), (False, math.inf))
        self.assertEqual(rl.allow("a", cost=10 ** 400), (False, math.inf))  # no OverflowError
        self.assertEqual(rl.allow("a", cost=2), (True, 0.0))  # nothing consumed

    def test_cost_just_below_burst(self):
        c, rl = mk(rate=1, burst=2)
        self.assertEqual(rl.allow("a", cost=1.999), (True, 0.0))


class R3Construction(unittest.TestCase):
    def test_bad_args(self):
        bads = [dict(rate=0, burst=1), dict(rate=-1, burst=1), dict(rate=1, burst=0),
                dict(rate=1, burst=-1), dict(rate=1, burst=1, strikes=-1),
                dict(rate=1, burst=1, penalty_seconds=-1),
                dict(rate=math.nan, burst=1), dict(rate=1, burst=math.nan),
                dict(rate=math.inf, burst=1), dict(rate="1", burst=1),
                dict(rate=1, burst=1, strikes=1.5), dict(rate=1, burst=1, strikes=True),
                dict(rate=1, burst=1, penalty_seconds=math.nan)]
        for kw in bads:
            with self.subTest(**kw):
                with self.assertRaises(ValueError):
                    RateLimiter(**kw)

    def test_boundary_just_valid(self):
        RateLimiter(1e-9, 1e-9)
        RateLimiter(1, 1, strikes=0, penalty_seconds=0)

    def test_bad_peer(self):
        _, rl = mk()
        for bad in ("", None, 1, b"a", ["a"]):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    rl.allow(bad)

    def test_defaults_work_with_real_clock(self):
        rl = RateLimiter(1, 1)
        self.assertEqual(rl.allow("a"), (True, 0.0))
        self.assertFalse(rl.allow("a")[0])


class R4Isolation(unittest.TestCase):
    def test_identities_independent(self):
        c, rl = mk(rate=1, burst=1, strikes=1, penalty_seconds=50)
        self.assertTrue(rl.allow("a")[0])
        self.assertFalse(rl.allow("a")[0])  # a is now penalised
        self.assertEqual(rl.allow("b"), (True, 0.0))
        self.assertEqual(rl.allow("b")[0], False)

    def test_whitespace_and_case_distinguish_peers(self):
        c, rl = mk(rate=1, burst=1)
        self.assertTrue(rl.allow("a")[0])
        self.assertTrue(rl.allow("A")[0])
        self.assertTrue(rl.allow("a ")[0])


class R5Concurrency(unittest.TestCase):
    def _hammer(self, rl, n, peer="a", headers=None):
        out, barrier = [], threading.Barrier(n)

        def w():
            barrier.wait()
            out.append(rl.allow(peer, headers)[0])
        ts = [threading.Thread(target=w) for _ in range(n)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        return sum(out)

    def test_exactly_floor_tokens_allowed_with_aggressive_thread_switching(self):
        import sys
        old = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)
        try:
            for _ in range(20):
                c, rl = mk(rate=1, burst=30)
                self.assertEqual(self._hammer(rl, 120), 30)
        finally:
            sys.setswitchinterval(old)

    def test_exactly_floor_tokens_allowed(self):
        for burst, n, want in ((50, 200, 50), (10.5, 20, 10), (100, 30, 30)):
            with self.subTest(burst=burst, n=n):
                c, rl = mk(rate=1, burst=burst)
                self.assertEqual(self._hammer(rl, n), want)

    def test_threads_many_identities(self):
        c, rl = mk(rate=1, burst=5)
        totals = {}

        def w(i):
            totals[i] = sum(rl.allow(f"id{i % 4}")[0] for _ in range(20))
        ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        # 8 threads * 20 calls over 4 identities, 5 tokens each.
        self.assertEqual(sum(totals.values()), 20)

    def test_concurrent_penalty_consistent(self):
        c, rl = mk(rate=1, burst=1, strikes=3, penalty_seconds=10)
        self.assertEqual(self._hammer(rl, 50), 1)
        self.assertEqual(rl._state["a"].penalty_until, 1010.0)


class E1Identity(unittest.TestCase):
    P = "10.0.0.1"

    def ident(self, peer, headers, trusted=("10.0.0.1", "10.0.0.2")):
        return RateLimiter(1, 1, trusted_proxies=trusted)._identity(peer, headers)

    def test_untrusted_peer_ignores_headers(self):
        self.assertEqual(self.ident("9.9.9.9", {"X-Forwarded-For": "1.1.1.1"}), "9.9.9.9")
        self.assertEqual(self.ident("9.9.9.9", {"X-Forwarded-For": "10.0.0.1"}), "9.9.9.9")

    def test_no_trusted_proxies_means_header_never_used(self):
        self.assertEqual(self.ident("9.9.9.9", {"X-Forwarded-For": "1.1.1.1"}, trusted=()), "9.9.9.9")

    def test_rightmost_untrusted_wins_spoof_prefix_ignored(self):
        h = {"X-Forwarded-For": "6.6.6.6, 1.1.1.1"}  # client forged 6.6.6.6, proxy appended 1.1.1.1
        self.assertEqual(self.ident(self.P, h), "1.1.1.1")

    def test_skips_trusted_from_right(self):
        h = {"X-Forwarded-For": "1.1.1.1, 3.3.3.3, 10.0.0.2, 10.0.0.1"}
        self.assertEqual(self.ident(self.P, h), "3.3.3.3")

    def test_header_name_case_insensitive(self):
        for name in ("x-forwarded-for", "X-FORWARDED-FOR", "X-Forwarded-For"):
            self.assertEqual(self.ident(self.P, {name: "1.1.1.1"}), "1.1.1.1")

    def test_whitespace_and_empty_entries(self):
        self.assertEqual(self.ident(self.P, {"X-Forwarded-For": " 1.1.1.1 ,, ,\t"}), "1.1.1.1")
        self.assertEqual(self.ident(self.P, {"X-Forwarded-For": "1.1.1.1, , 10.0.0.2 ,"}), "1.1.1.1")

    def test_fallback_to_peer(self):
        for h in (None, {}, {"Other": "1.1.1.1"}, {"X-Forwarded-For": ""},
                  {"X-Forwarded-For": " , ,"}, {"X-Forwarded-For": None},
                  {"X-Forwarded-For": b"1.1.1.1"}, {"X-Forwarded-For": ["1.1.1.1"]},
                  {"X-Forwarded-For": "10.0.0.1, 10.0.0.2"}, "not a dict", 5, {1: "x"}):
            with self.subTest(h=h):
                self.assertEqual(self.ident(self.P, h), self.P)

    def test_repeated_header_different_case_is_joined(self):
        h = {"x-forwarded-for": "1.1.1.1", "X-Forwarded-For": "2.2.2.2"}
        self.assertEqual(self.ident(self.P, h), "2.2.2.2")
        h = {"x-forwarded-for": "1.1.1.1", "X-Forwarded-For": 5}
        self.assertEqual(self.ident(self.P, h), self.P)

    def test_trusted_proxies_accepts_set_list_and_single_str(self):
        for t in ({"10.0.0.1"}, ["10.0.0.1"], frozenset({"10.0.0.1"}), "10.0.0.1"):
            self.assertEqual(self.ident(self.P, {"X-Forwarded-For": "1.1.1.1"}, trusted=t), "1.1.1.1")
        self.assertEqual(self.ident("1", {"X-Forwarded-For": "2"}, trusted="10.0.0.1"), "1")  # no substring match

    def test_shared_bucket_via_proxy_and_direct(self):
        c, rl = mk(rate=1, burst=2, trusted_proxies={self.P})
        h = {"X-Forwarded-For": "1.1.1.1"}
        self.assertTrue(rl.allow(self.P, h)[0])
        self.assertTrue(rl.allow("1.1.1.1")[0])  # same bucket, direct
        self.assertFalse(rl.allow(self.P, h)[0])
        self.assertFalse(rl.allow("1.1.1.1")[0])

    def test_clients_behind_proxy_not_throttled_together(self):
        c, rl = mk(rate=1, burst=1, trusted_proxies={self.P})
        self.assertTrue(rl.allow(self.P, {"X-Forwarded-For": "1.1.1.1"})[0])
        self.assertTrue(rl.allow(self.P, {"X-Forwarded-For": "2.2.2.2"})[0])
        self.assertFalse(rl.allow(self.P, {"X-Forwarded-For": "1.1.1.1"})[0])

    def test_untrusted_cannot_choose_identity(self):
        c, rl = mk(rate=1, burst=1, trusted_proxies={self.P})
        self.assertTrue(rl.allow("9.9.9.9", {"X-Forwarded-For": "a"})[0])
        # Rotating the header gains nothing.
        for i in range(5):
            self.assertFalse(rl.allow("9.9.9.9", {"X-Forwarded-For": f"fresh{i}"})[0])

    def test_header_with_invalid_cost_still_raises(self):
        c, rl = mk(trusted_proxies={self.P})
        with self.assertRaises(ValueError):
            rl.allow(self.P, {"X-Forwarded-For": "1.1.1.1"}, cost=0)


class E2PenaltyBox(unittest.TestCase):
    def box(self, strikes=2, pen=10, rate=1, burst=1, **kw):
        c, rl = mk(rate=rate, burst=burst, strikes=strikes, penalty_seconds=pen, **kw)
        return c, rl

    def test_strikes_th_denial_returns_normal_denial_then_penalty(self):
        c, rl = self.box()
        self.assertTrue(rl.allow("a")[0])
        self.assertEqual(rl.allow("a"), (False, 1.0))   # strike 1
        self.assertEqual(rl.allow("a"), (False, 1.0))   # strike 2: normal retry, penalty starts
        self.assertEqual(rl.allow("a"), (False, 10.0))  # now penalised
        c.advance(4)
        self.assertEqual(rl.allow("a"), (False, 6.0))

    def test_exact_end_of_penalty_is_inclusive_end(self):
        c, rl = self.box()
        rl.allow("a"); rl.allow("a"); rl.allow("a")
        c.advance(9.75)
        self.assertEqual(rl.allow("a"), (False, 0.25))  # clock < penalty_until
        c.advance(0.25)  # clock == penalty_until
        self.assertEqual(rl.allow("a"), (True, 0.0))  # bucket refilled meanwhile

    def test_bucket_refills_during_penalty_but_is_not_spent(self):
        c, rl = self.box(burst=4, rate=1)
        rl.allow("a", cost=4)
        rl.allow("a"); rl.allow("a")  # 2 strikes
        c.advance(2)
        self.assertEqual(rl.allow("a", cost=1)[0], False)  # penalised even though tokens exist
        c.advance(8)
        self.assertEqual(rl.allow("a", cost=4), (True, 0.0))  # all 4 tokens available

    def test_strike_count_zero_after_penalty(self):
        c, rl = self.box()
        rl.allow("a"); rl.allow("a"); rl.allow("a")
        c.advance(10)
        self.assertTrue(rl.allow("a")[0])
        self.assertEqual(rl.allow("a"), (False, 1.0))  # strike 1 only
        self.assertEqual(rl.allow("a"), (False, 1.0))  # strike 2: penalty again
        self.assertEqual(rl.allow("a")[1], 10.0)

    def test_strike_count_is_zero_after_penalty_even_if_next_call_is_denied(self):
        c, rl = self.box(strikes=2, burst=2)
        rl.allow("a", cost=3); rl.allow("a", cost=3)  # penalty starts
        c.advance(10)
        self.assertEqual(rl.allow("a", cost=3), (False, math.inf))  # strike 1, not a penalty
        self.assertEqual(rl.allow("a", cost=1), (True, 0.0))

    def test_penalised_calls_are_not_strikes(self):
        c, rl = self.box()
        rl.allow("a"); rl.allow("a"); rl.allow("a")
        for _ in range(50):
            rl.allow("a")
        c.advance(10)
        self.assertTrue(rl.allow("a")[0])
        self.assertEqual(rl.allow("a"), (False, 1.0))
        self.assertEqual(rl.allow("a"), (False, 1.0))
        self.assertEqual(rl.allow("a")[1], 10.0)  # needed a fresh full count of 2

    def test_success_resets_strikes(self):
        c, rl = self.box(strikes=2, burst=1, rate=1)
        rl.allow("a")
        self.assertFalse(rl.allow("a")[0])  # strike 1
        c.advance(1)
        self.assertTrue(rl.allow("a")[0])  # reset
        self.assertFalse(rl.allow("a")[0])  # strike 1 again, not 2
        self.assertEqual(rl.allow("a"), (False, 1.0))  # strike 2, still normal denial
        self.assertEqual(rl.allow("a")[1], 10.0)

    def test_strikes_minus_one_denials_do_not_penalise(self):
        c, rl = self.box(strikes=3)
        rl.allow("a")
        rl.allow("a"); rl.allow("a")  # 2 denials < 3
        self.assertEqual(rl.allow("a"), (False, 1.0))  # 3rd denial: normal
        self.assertEqual(rl.allow("a")[1], 10.0)       # 4th call: penalty

    def test_strikes_one(self):
        c, rl = self.box(strikes=1)
        rl.allow("a")
        self.assertEqual(rl.allow("a"), (False, 1.0))
        self.assertEqual(rl.allow("a"), (False, 10.0))

    def test_oversize_cost_counts_as_strike(self):
        c, rl = self.box(strikes=2, burst=2)
        self.assertEqual(rl.allow("a", cost=3), (False, math.inf))
        self.assertEqual(rl.allow("a", cost=3), (False, math.inf))  # penalty starts
        self.assertEqual(rl.allow("a", cost=1), (False, 10.0))
        self.assertEqual(rl.allow("a", cost=3), (False, 10.0))

    def test_valueerror_does_not_count_or_get_penalised(self):
        c, rl = self.box(strikes=2, burst=1)
        rl.allow("a")
        rl.allow("a")  # strike 1
        with self.assertRaises(ValueError):
            rl.allow("a", cost=-1)
        self.assertEqual(rl.allow("a"), (False, 1.0))  # strike 2 (ValueError did not count)
        with self.assertRaises(ValueError):  # validation happens before penalty
            rl.allow("a", cost=0)
        with self.assertRaises(ValueError):
            rl.allow("")
        self.assertEqual(rl.allow("a")[1], 10.0)

    def test_strikes_zero_disables(self):
        c, rl = self.box(strikes=0, pen=100)
        rl.allow("a")
        for _ in range(100):
            self.assertEqual(rl.allow("a"), (False, 1.0))
        c.advance(1)
        self.assertTrue(rl.allow("a")[0])

    def test_penalty_zero_seconds_is_noop(self):
        c, rl = self.box(strikes=1, pen=0)
        rl.allow("a")
        for _ in range(3):
            self.assertEqual(rl.allow("a"), (False, 1.0))

    def test_penalty_isolated_per_identity_and_not_proxy(self):
        P = "10.0.0.1"
        c, rl = self.box(strikes=1, burst=1, trusted_proxies={P})
        bad = {"X-Forwarded-For": "1.1.1.1"}
        good = {"X-Forwarded-For": "2.2.2.2"}
        self.assertTrue(rl.allow(P, bad)[0])
        self.assertEqual(rl.allow(P, bad), (False, 1.0))
        self.assertEqual(rl.allow(P, bad), (False, 10.0))   # 1.1.1.1 penalised
        self.assertTrue(rl.allow(P, good)[0])                # other client fine
        self.assertTrue(rl.allow(P)[0])                      # proxy itself fine
        self.assertEqual(rl.allow("1.1.1.1")[1], 10.0)       # same identity, direct
        # Untrusted peer claiming the penalised address is its own identity, not 1.1.1.1.
        self.assertTrue(rl.allow("9.9.9.9", bad)[0])

    def test_clock_backwards_inside_penalty_lengthens_retry_consistently(self):
        c, rl = self.box(strikes=1)
        rl.allow("a"); rl.allow("a")
        c.advance(-5)
        self.assertEqual(rl.allow("a"), (False, 15.0))


class E3BoundaryAudit(unittest.TestCase):
    """Limit-1 / limit / limit+1 for each boundary the reviewer asked about."""

    def test_tokens_vs_cost(self):
        for have, want_ok in ((0.75, False), (1.0, True), (1.25, True)):
            with self.subTest(tokens=have):
                c, rl = mk(rate=1, burst=4)
                rl.allow("a", cost=4)
                c.advance(have)
                ok, retry = rl.allow("a")
                self.assertEqual(ok, want_ok)
                self.assertEqual(retry, 0.0 if ok else 0.25)

    def test_cost_vs_burst(self):
        for cost, want in ((3.75, (True, 0.0)), (4, (True, 0.0)), (4.25, (False, math.inf)), (5, (False, math.inf))):
            with self.subTest(cost=cost):
                c, rl = mk(rate=1, burst=4)
                self.assertEqual(rl.allow("a", cost=cost), want)

    def test_clock_vs_penalty_until(self):
        for dt, want in ((9.75, (False, 0.25)), (10, (True, 0.0)), (10.25, (True, 0.0))):
            with self.subTest(dt=dt):
                c, rl = mk(rate=1, burst=1, strikes=1, penalty_seconds=10)
                rl.allow("a"); rl.allow("a")  # penalty starts at t=1000, ends 1010
                c.advance(dt)
                self.assertEqual(rl.allow("a"), want)

    def test_strike_counts(self):
        for n_denials, penalised_next in ((1, False), (2, False), (3, True)):
            with self.subTest(denials=n_denials):
                c, rl = mk(rate=1, burst=1, strikes=3, penalty_seconds=10)
                rl.allow("a")
                for _ in range(n_denials):
                    self.assertEqual(rl.allow("a"), (False, 1.0))  # each denial normal, incl. 3rd
                self.assertEqual(rl.allow("a")[1] == 10.0, penalised_next)

    def test_zero_and_extremes(self):
        _, rl = mk()
        for bad in (0, 1e-300 * 0, -1e-300):
            with self.assertRaises(ValueError):
                rl.allow("a", cost=bad)
        self.assertTrue(rl.allow("a", cost=1e-300)[0])  # smallest positive real is valid


class Load(unittest.TestCase):
    def test_sustained_flood_bounded_by_supply(self):
        c, rl = mk(rate=10, burst=20)
        allowed = 0
        for _ in range(100_000):  # 1000 req/s for 100 s
            c.advance(0.001)
            allowed += rl.allow("flood")[0]
        supply = 20 + 10 * 100
        self.assertLessEqual(allowed, supply)
        self.assertGreaterEqual(allowed, supply - 3)

    def test_burst_then_steady_client_never_throttled_despite_neighbour_flood(self):
        c, rl = mk(rate=8, burst=20)
        for _ in range(20):
            self.assertTrue(rl.allow("polite")[0])  # initial burst of 20
        for step in range(800):  # then exactly at the sustained rate (1/8 s), 100 s
            c.advance(0.125)
            for _ in range(50):
                rl.allow("flood")
            self.assertTrue(rl.allow("polite")[0], step)

    def test_many_identities_and_idle_pruning(self):
        c, rl = mk(rate=1, burst=2)
        for i in range(1000):
            self.assertTrue(rl.allow(f"id{i}")[0])
        self.assertEqual(len(rl._state), 1000)
        c.advance(10)  # everyone refilled to full
        for i in range(100):  # crossing 1024 entries triggers a prune
            rl.allow(f"new{i}")
        self.assertLess(len(rl._state), 200)
        # A pruned identity behaves exactly like a fresh one.
        self.assertTrue(rl.allow("id1", cost=2)[0])
        self.assertFalse(rl.allow("id1")[0])

    def test_prune_keeps_throttled_and_penalised(self):
        c, rl = mk(rate=1, burst=1, strikes=1, penalty_seconds=1000)
        rl.allow("pen"); rl.allow("pen"); rl.allow("pen")  # penalised
        rl.allow("drained")  # empty bucket
        for i in range(900):
            rl.allow(f"x{i}")
        c.advance(5)  # all but pen refilled to full
        for i in range(200):  # crosses 1024 entries: prune runs
            rl.allow(f"y{i}")
        self.assertIn("pen", rl._state)
        self.assertNotIn("x0", rl._state)
        self.assertEqual(rl.allow("pen")[1], 1000 - 5)

    def test_throughput_smoke_many_calls(self):
        c, rl = mk(rate=1000, burst=1000)
        for i in range(50_000):
            rl.allow(f"id{i % 50}")
        self.assertEqual(len(rl._state), 50)


if __name__ == "__main__":
    unittest.main()
