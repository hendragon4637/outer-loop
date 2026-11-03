import math, sys, threading, unittest

from ratelimit import RateLimiter


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def mk(rate=1, burst=3, **kw):
    c = Clock()
    return RateLimiter(rate, burst, clock=c, **kw), c


class TestR1Bucket(unittest.TestCase):
    def test_starts_full_and_drains(self):
        rl, c = mk(1, 3)
        self.assertEqual([rl.allow("a")[0] for _ in range(4)], [True, True, True, False])

    def test_allow_returns_zero_retry(self):
        rl, c = mk()
        self.assertEqual(rl.allow("a"), (True, 0.0))

    def test_denied_retry_after_and_no_cost(self):
        rl, c = mk(2, 2)
        rl.allow("a"); rl.allow("a")
        ok, r = rl.allow("a")
        self.assertFalse(ok); self.assertAlmostEqual(r, 0.5)
        # denial consumed nothing: after exactly r seconds one call passes
        c.t += 0.5
        self.assertEqual(rl.allow("a"), (True, 0.0))

    def test_exact_tokens_enough(self):
        rl, c = mk(1, 5)
        self.assertTrue(rl.allow("a", cost=5)[0])
        self.assertEqual(rl.allow("a", cost=1)[0], False)

    def test_refill_continuous_and_capped(self):
        rl, c = mk(1, 3)
        for _ in range(3): rl.allow("a")
        c.t += 1.5
        self.assertTrue(rl.allow("a")[0])          # 1.5 -> 0.5
        self.assertFalse(rl.allow("a")[0])
        c.t += 1000
        self.assertEqual([rl.allow("a")[0] for _ in range(4)], [True, True, True, False])

    def test_denied_retry_with_partial_tokens(self):
        rl, c = mk(4, 4)
        rl.allow("a", cost=4)
        c.t += 0.25                                   # 1 token
        ok, r = rl.allow("a", cost=3)
        self.assertFalse(ok); self.assertAlmostEqual(r, 0.5)

    def test_clock_backwards_no_time_passes(self):
        rl, c = mk(1, 2)
        rl.allow("a"); rl.allow("a")
        c.t -= 100
        self.assertFalse(rl.allow("a")[0])
        c.t = 1000.0                                   # back to old reading: still no time passed
        self.assertFalse(rl.allow("a")[0])
        c.t = 1001.0
        self.assertTrue(rl.allow("a")[0])

    def test_backwards_clock_loses_no_tokens(self):
        rl, c = mk(1, 2)
        rl.allow("x")                                  # 1 token left, reference 1000
        c.t -= 100
        self.assertTrue(rl.allow("x")[0])              # backwards must not subtract tokens

    def test_reference_never_moves_backwards(self):
        rl, c = mk(1, 2)
        rl.allow("a"); rl.allow("a")
        c.t = 1001.0; rl.allow("a")                    # uses the 1 refilled token
        c.t = 990.0; rl.allow("a")                     # backwards, denied
        c.t = 1001.5                                   # only 0.5 s since the reference 1001.0
        ok, r = rl.allow("a")
        self.assertFalse(ok); self.assertAlmostEqual(r, 0.5)


class TestR2Cost(unittest.TestCase):
    def test_bad_cost_raises_and_keeps_state(self):
        rl, c = mk(1, 2)
        for bad in (0, -1, True, False, float("nan"), float("inf"), -math.inf, "1", None, [1]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                rl.allow("a", cost=bad)
        self.assertEqual([rl.allow("a")[0] for _ in range(3)], [True, True, False])

    def test_float_cost(self):
        rl, c = mk(1, 1)
        self.assertTrue(rl.allow("a", cost=0.5)[0])
        self.assertTrue(rl.allow("a", cost=0.5)[0])
        self.assertFalse(rl.allow("a", cost=0.5)[0])

    def test_cost_above_burst_inf_no_cost(self):
        rl, c = mk(1, 3)
        self.assertEqual(rl.allow("a", cost=3.0001), (False, math.inf))
        self.assertEqual([rl.allow("a")[0] for _ in range(3)], [True, True, True])

    def test_cost_equal_burst_allowed_when_full(self):
        rl, c = mk(1, 3)
        self.assertEqual(rl.allow("a", cost=3), (True, 0.0))


class TestR3Construction(unittest.TestCase):
    def test_bad_args(self):
        for kw in (dict(rate=0, burst=1), dict(rate=-1, burst=1), dict(rate=1, burst=0),
                   dict(rate=1, burst=-1), dict(rate=1, burst=1, strikes=-1),
                   dict(rate=1, burst=1, penalty_seconds=-0.1)):
            with self.assertRaises(ValueError, msg=str(kw)):
                RateLimiter(**kw)

    def test_zero_strikes_and_penalty_ok(self):
        RateLimiter(1, 1, strikes=0, penalty_seconds=0)

    def test_bad_peer(self):
        rl, c = mk()
        for bad in ("", None, 5, b"a", ["a"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                rl.allow(bad)


class TestR4Isolation(unittest.TestCase):
    def test_identities_independent(self):
        rl, c = mk(1, 1)
        self.assertTrue(rl.allow("a")[0]); self.assertFalse(rl.allow("a")[0])
        self.assertTrue(rl.allow("b")[0])


class TestR5Concurrency(unittest.TestCase):
    def setUp(self):                                   # make thread switches frequent so a missing lock shows
        self._si = sys.getswitchinterval(); sys.setswitchinterval(1e-6)

    def tearDown(self):
        sys.setswitchinterval(self._si)

    def _hammer(self, rl, n, peer="a"):
        res, bar = [], threading.Barrier(n)
        def w():
            bar.wait(); res.append(rl.allow(peer)[0])
        ts = [threading.Thread(target=w) for _ in range(n)]
        [t.start() for t in ts]; [t.join() for t in ts]
        return sum(res)

    def test_exact_count(self):
        for burst, n in ((5, 50), (50, 20), (7, 7)):
            for _ in range(20):
                rl, c = mk(1, burst)
                self.assertEqual(self._hammer(rl, n), min(n, burst))

    def test_slow_identity_hash_forces_interleaving(self):
        import time as _t
        class SlowKey(str):                            # hashing yields the GIL: exposes a missing lock deterministically
            def __hash__(self):
                _t.sleep(0.002); return str.__hash__(self)
        rl, c = mk(1, 5)
        n, res, bar = 20, [], threading.Barrier(20)
        def w():
            bar.wait(); res.append(rl.allow(SlowKey("a"))[0])
        ts = [threading.Thread(target=w) for _ in range(n)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sum(res), 5)

    def test_fractional_tokens_floor(self):
        rl, c = mk(1, 5)
        for _ in range(5): rl.allow("a")
        c.t += 2.7
        self.assertEqual(self._hammer(rl, 20), 2)

    def test_many_identities(self):
        rl, c = mk(1, 2)
        n = 40
        res, bar = [], threading.Barrier(n)
        def w(i):
            bar.wait(); res.append(sum(rl.allow("k%d" % (i % 4))[0] for _ in range(5)))
        ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sum(res), 4 * 2)


TRUSTED = ("10.0.0.1", "10.0.0.2")


def mkx(rate=1, burst=3, **kw):
    c = Clock()
    return RateLimiter(rate, burst, clock=c, trusted_proxies=TRUSTED, **kw), c


def drain(rl, peer, headers=None):
    n = 0
    while rl.allow(peer, headers)[0]:
        n += 1
    return n


class TestE1Identity(unittest.TestCase):
    def test_untrusted_peer_headers_ignored(self):
        rl, c = mkx(1, 1)
        h = {"X-Forwarded-For": "1.1.1.1"}
        self.assertTrue(rl.allow("9.9.9.9", h)[0])
        self.assertFalse(rl.allow("9.9.9.9", {"X-Forwarded-For": "2.2.2.2"})[0])   # spoof gets no fresh bucket
        self.assertTrue(rl.allow("1.1.1.1")[0])                                     # spoofed value untouched

    def test_trusted_peer_uses_header(self):
        rl, c = mkx(1, 1)
        self.assertTrue(rl.allow("10.0.0.1", {"X-Forwarded-For": "1.1.1.1"})[0])
        self.assertFalse(rl.allow("10.0.0.1", {"X-Forwarded-For": "1.1.1.1"})[0])
        self.assertTrue(rl.allow("10.0.0.1", {"X-Forwarded-For": "2.2.2.2"})[0])    # other client behind gateway
        self.assertTrue(rl.allow("10.0.0.1")[0])                                    # gateway itself

    def test_header_name_case_insensitive(self):
        for name in ("x-forwarded-for", "X-FORWARDED-FOR", "X-Forwarded-For"):
            rl, c = mkx(1, 1)
            rl.allow("10.0.0.1", {name: "1.1.1.1"})
            self.assertFalse(rl.allow("1.1.1.1")[0], name)

    def test_scan_from_right_skips_trusted(self):
        rl, c = mkx(1, 1)
        rl.allow("10.0.0.1", {"X-Forwarded-For": "6.6.6.6, 1.1.1.1, 10.0.0.2"})
        self.assertFalse(rl.allow("1.1.1.1")[0])
        self.assertTrue(rl.allow("6.6.6.6")[0])      # client-supplied left part is not used

    def test_client_forged_left_entries_do_not_choose_identity(self):
        rl, c = mkx(1, 1)
        for forged in ("a", "b", "c", "d"):
            rl.allow("10.0.0.1", {"X-Forwarded-For": forged + ", 1.1.1.1"})
        self.assertFalse(rl.allow("1.1.1.1")[0])

    def test_whitespace_and_empty_entries(self):
        rl, c = mkx(1, 1)
        rl.allow("10.0.0.1", {"X-Forwarded-For": " 1.1.1.1 ,, 10.0.0.2 , ,"})
        self.assertFalse(rl.allow("1.1.1.1")[0])

    def test_fallback_to_peer(self):
        for h in (None, {}, {"X-Forwarded-For": ""}, {"X-Forwarded-For": " , ,"}, {"X-Forwarded-For": None},
                  {"X-Forwarded-For": 5}, {"X-Forwarded-For": ["1.1.1.1"]}, {"X-Forwarded-For": b"1.1.1.1"},
                  {"X-Forwarded-For": "10.0.0.2, 10.0.0.1"}, {"Other": "1.1.1.1"}, "garbage", ["X-Forwarded-For"]):
            rl, c = mkx(1, 1)
            rl.allow("10.0.0.1", h)
            self.assertFalse(rl.allow("10.0.0.1")[0], repr(h))
            self.assertTrue(rl.allow("1.1.1.1")[0], repr(h))

    def test_direct_and_proxied_share_bucket(self):
        rl, c = mkx(1, 2)
        rl.allow("1.1.1.1"); rl.allow("10.0.0.1", {"X-Forwarded-For": "1.1.1.1"})
        self.assertFalse(rl.allow("1.1.1.1")[0])

    def test_multi_casing_headers_joined(self):
        rl, c = mkx(1, 1)
        rl.allow("10.0.0.1", {"x-forwarded-for": "6.6.6.6", "X-Forwarded-For": "1.1.1.1"})
        self.assertFalse(rl.allow("1.1.1.1")[0])
        rl2, c = mkx(1, 1)
        rl2.allow("10.0.0.1", {"x-forwarded-for": 3, "X-Forwarded-For": "1.1.1.1"})
        self.assertFalse(rl2.allow("10.0.0.1")[0])      # non-str among matches -> peer

    def test_trusted_proxies_variants(self):
        for tp in (["10.0.0.1"], {"10.0.0.1"}, ("10.0.0.1",), iter(["10.0.0.1"]), "10.0.0.1".split()):
            rl = RateLimiter(1, 1, clock=Clock(), trusted_proxies=tp)
            rl.allow("10.0.0.1", {"X-Forwarded-For": "1.1.1.1"})
            self.assertFalse(rl.allow("1.1.1.1")[0])

    def test_validation_before_identity(self):
        rl, c = mkx(1, 2)
        with self.assertRaises(ValueError):
            rl.allow("10.0.0.1", {"X-Forwarded-For": "1.1.1.1"}, cost=0)
        with self.assertRaises(ValueError):
            rl.allow("", {"X-Forwarded-For": "1.1.1.1"})
        self.assertEqual(drain(rl, "1.1.1.1"), 2)      # no state was touched

    def test_concurrent_through_proxy(self):
        rl, c = mkx(1, 5)
        n, res, bar = 30, [], threading.Barrier(30)
        def w(i):
            bar.wait(); res.append(rl.allow("10.0.0.1", {"X-Forwarded-For": "7.7.7.7, 10.0.0.2"})[0])
        ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sum(res), 5)


def pen(strikes=3, penalty=10, rate=0.001, burst=1, **kw):
    """Slow-refill limiter: bucket stays empty for the duration of the penalty tests."""
    c = Clock()
    return RateLimiter(rate, burst, clock=c, strikes=strikes, penalty_seconds=penalty, **kw), c


class TestE2Penalty(unittest.TestCase):
    def test_strikes_th_denial_is_normal_then_penalty(self):
        rl, c = pen()
        self.assertTrue(rl.allow("a")[0])
        for _ in range(3):                                   # denials 1, 2 and the strikes-th
            ok, r = rl.allow("a")
            self.assertFalse(ok); self.assertAlmostEqual(r, 1 / 0.001, delta=1e-6)   # normal retry_after
        c.t += 4
        self.assertEqual(rl.allow("a"), (False, 6.0))        # strikes+1-th: penalty retry, starts at 3rd call's clock

    def test_success_resets_strikes(self):
        rl, c = pen(rate=1, burst=1)
        rl.allow("a")
        rl.allow("a"); rl.allow("a")                          # 2 strikes
        c.t += 1
        self.assertTrue(rl.allow("a")[0])                     # reset
        rl.allow("a"); rl.allow("a")                          # 2 strikes again, no penalty yet
        ok, r = rl.allow("a")                                 # 3rd strike: normal denial
        self.assertFalse(ok); self.assertAlmostEqual(r, 1.0)
        self.assertEqual(rl.allow("a"), (False, 10.0))

    def test_penalty_consumes_nothing_but_bucket_refills(self):
        rl, c = pen(rate=1, burst=2, penalty=5, strikes=2)
        rl.allow("a", cost=2)
        rl.allow("a"); rl.allow("a")                          # 2 strikes at t0 -> penalty until t0+5
        c.t += 2.5
        self.assertEqual(rl.allow("a"), (False, 2.5))
        c.t += 2.5                                            # exactly penalty_until: over
        self.assertEqual(rl.allow("a", cost=2), (True, 0.0))  # refilled to burst meanwhile

    def test_boundary_exactly_at_penalty_until_and_just_before(self):
        rl, c = pen(rate=1, burst=1, strikes=1, penalty=4)
        rl.allow("a")
        rl.allow("a")                                         # strike 1 -> penalty until 4
        c.t += 3.999
        ok, r = rl.allow("a"); self.assertFalse(ok); self.assertAlmostEqual(r, 0.001, places=6)
        c.t = 1004.0
        self.assertEqual(rl.allow("a"), (True, 0.0))

    def test_penalty_calls_do_not_extend_or_count(self):
        rl, c = pen(strikes=2, penalty=10)
        rl.allow("a"); rl.allow("a"); rl.allow("a")           # penalty starts at t0
        for dt in (1, 1, 1):
            c.t += dt; rl.allow("a")                          # penalised calls, no new penalty
        c.t = 1010.0                                          # penalty over exactly here
        ok, r = rl.allow("a")
        self.assertFalse(ok); self.assertGreater(r, 10)       # normal denial (bucket empty): strike 1 only
        ok, r = rl.allow("a")
        self.assertFalse(ok); self.assertGreater(r, 10)       # strike 2 -> penalty starts now
        self.assertEqual(rl.allow("a"), (False, 10.0))

    def test_cost_above_burst_counts_strike(self):
        rl, c = pen(strikes=2)
        self.assertEqual(rl.allow("a", cost=5), (False, math.inf))
        self.assertEqual(rl.allow("a", cost=5), (False, math.inf))
        self.assertEqual(rl.allow("a", cost=1), (False, 10.0))   # even a payable cost is penalised

    def test_valueerror_does_not_count_or_reset(self):
        rl, c = pen(strikes=2, rate=1, burst=1)
        rl.allow("a"); rl.allow("a")                          # strike 1
        with self.assertRaises(ValueError): rl.allow("a", cost=0)
        ok, _ = rl.allow("a"); self.assertFalse(ok)           # strike 2 -> penalty
        with self.assertRaises(ValueError): rl.allow("a", cost=-1)   # validation precedes penalty
        self.assertEqual(rl.allow("a")[1], 10.0)

    def test_valueerror_does_not_count_toward_strikes(self):
        rl, c = pen(strikes=2)
        rl.allow("a")
        for _ in range(5):
            with self.assertRaises(ValueError): rl.allow("a", cost=float("nan"))
        self.assertFalse(rl.allow("a")[0])                    # only strike 1
        self.assertNotEqual(rl.allow("a")[1], 10.0)           # strike 2: normal denial, no penalty yet
        self.assertEqual(rl.allow("a")[1], 10.0)

    def test_per_identity_and_not_per_proxy(self):
        rl, c = pen(strikes=2, trusted_proxies=TRUSTED)
        bad = {"X-Forwarded-For": "1.1.1.1"}
        good = {"X-Forwarded-For": "2.2.2.2"}
        rl.allow("10.0.0.1", bad)
        for _ in range(2): rl.allow("10.0.0.1", bad)
        self.assertEqual(rl.allow("10.0.0.1", bad)[1], 10.0)          # penalised client
        self.assertTrue(rl.allow("10.0.0.1", good)[0])                # other client behind proxy
        self.assertTrue(rl.allow("10.0.0.1")[0])                      # the proxy itself
        self.assertEqual(rl.allow("1.1.1.1")[1], 10.0)                # same address direct: same identity

    def test_other_identity_unaffected(self):
        rl, c = pen(strikes=1)
        rl.allow("a"); rl.allow("a")
        self.assertTrue(rl.allow("b")[0])

    def test_strikes_zero_disabled(self):
        rl, c = pen(strikes=0, rate=1, burst=1)
        rl.allow("a")
        for _ in range(50): self.assertLess(rl.allow("a")[1], 2)
        c.t += 1
        self.assertTrue(rl.allow("a")[0])

    def test_penalty_seconds_zero(self):
        rl, c = pen(strikes=1, penalty=0, rate=1, burst=1)
        rl.allow("a")
        ok, r = rl.allow("a"); self.assertFalse(ok)
        c.t += 1
        self.assertTrue(rl.allow("a")[0])                     # no penalty window at all

    def test_after_penalty_counter_is_zero(self):
        rl, c = pen(strikes=2, penalty=10)
        rl.allow("a"); rl.allow("a"); rl.allow("a")
        c.t += 10
        ok, r = rl.allow("a"); self.assertFalse(ok); self.assertGreater(r, 10)   # strike 1, not penalised
        c.t += 1
        ok, r = rl.allow("a"); self.assertGreater(r, 10)                         # strike 2 (normal retry)
        self.assertEqual(rl.allow("a")[1], 10.0)

    def test_clock_backwards_inside_penalty(self):
        rl, c = pen(strikes=1, penalty=10)
        rl.allow("a"); rl.allow("a")
        c.t -= 5
        self.assertEqual(rl.allow("a"), (False, 15.0))        # A5: raw comparison, no clamp

    def test_concurrent_with_penalty(self):
        rl, c = pen(strikes=3, penalty=10, burst=5, rate=1)
        n, res, bar = 40, [], threading.Barrier(40)
        def w():
            bar.wait(); res.append(rl.allow("a"))
        ts = [threading.Thread(target=w) for _ in range(n)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(sum(r[0] for r in res), 5)
        self.assertEqual(sum(1 for r in res if r[1] == 10.0), n - 5 - 3)   # exactly strikes normal denials, rest penalty


class TestBoundaries(unittest.TestCase):
    """E3: limit-1 / limit / limit+1 for every limit. All values are binary-exact."""

    def test_tokens_vs_cost(self):
        for tokens, expect in ((0.75, False), (1.0, True), (1.25, True)):
            rl, c = mk(4, 4)
            rl.allow("a", cost=4)
            c.t += tokens / 4                                 # refill to `tokens`
            ok, r = rl.allow("a", cost=1)
            self.assertEqual(ok, expect, tokens)
            if not ok:
                self.assertAlmostEqual(r, 0.0625)             # (1 - 0.75) / 4

    def test_cost_vs_burst(self):
        for cost, expect in ((2.75, (True, 0.0)), (3, (True, 0.0)), (3.25, (False, math.inf))):
            rl, c = mk(1, 3)
            self.assertEqual(rl.allow("a", cost=cost), expect, cost)
            # consumed only on success
            self.assertEqual(rl.allow("a", cost=0.25)[0], cost == 3.25 or cost == 2.75)

    def test_penalty_until_limit(self):
        for dt, in_penalty in ((-0.5, True), (0.0, False), (0.5, False)):
            rl, c = pen(strikes=1, penalty=4, rate=1, burst=1)
            rl.allow("a"); rl.allow("a")                      # penalty until t0+4
            c.t += 4 + dt
            ok, r = rl.allow("a")
            self.assertEqual(ok, not in_penalty, dt)
            if in_penalty:
                self.assertEqual(r, 0.5)

    def test_strike_count_limit(self):
        # strikes=2: denial 1 (limit-1) and denial 2 (limit) are both normal answers; denial 3 (limit+1) is the penalty
        rl, c = pen(strikes=2, penalty=10)
        rl.allow("a")
        r1 = rl.allow("a")[1]; r2 = rl.allow("a")[1]; r3 = rl.allow("a")[1]
        self.assertGreater(r1, 10); self.assertGreater(r2, 10); self.assertEqual(r3, 10.0)

    def test_strike_count_limit_minus_one_then_success(self):
        rl, c = pen(strikes=3, rate=1, burst=1)
        rl.allow("a"); rl.allow("a"); rl.allow("a")           # 2 denials = strikes-1
        c.t += 1
        self.assertTrue(rl.allow("a")[0])
        rl.allow("a"); rl.allow("a")                          # counter restarted: 2 more, still no penalty
        self.assertLess(rl.allow("a")[1], 2)                  # 3rd: normal denial
        self.assertEqual(rl.allow("a")[1], 10.0)

    def test_strikes_one(self):
        rl, c = pen(strikes=1)
        rl.allow("a")
        self.assertGreater(rl.allow("a")[1], 10)              # first denial = the strike, normal answer
        self.assertEqual(rl.allow("a")[1], 10.0)


class TestLoad(unittest.TestCase):
    def test_invariant_sequential_many_identities(self):
        import time as _t
        c = Clock(0.0)
        rl = RateLimiter(10, 20, clock=c)
        allowed = {}
        t0 = _t.perf_counter()
        calls = 0
        for step in range(2000):
            c.t = step * 0.01                                 # 100 steps/s
            for i in range(100):
                calls += 1
                if rl.allow("id%d" % i)[0]:
                    allowed[i] = allowed.get(i, 0) + 1
        self.dt, self.calls = _t.perf_counter() - t0, calls
        horizon = 19.99
        for i in range(100):
            self.assertLessEqual(allowed[i], 20 + 10 * horizon + 1e-6)     # never more than burst + rate*T
            self.assertGreaterEqual(allowed[i], 10 * horizon)             # never starves
        print("\nload seq: %d calls in %.2fs (%.0f calls/s)" % (calls, self.dt, calls / self.dt))

    def test_threaded_shared_identity(self):
        import time as _t
        tick = [0.0]
        def clock():                                          # called under the limiter lock: monotone
            tick[0] += 0.001
            return tick[0]
        rl = RateLimiter(100, 50, clock=clock)
        n_thr, per = 8, 5000
        out = []
        def w():
            out.append(sum(rl.allow("same")[0] for _ in range(per)))
        ts = [threading.Thread(target=w) for _ in range(n_thr)]
        t0 = _t.perf_counter()
        [t.start() for t in ts]; [t.join() for t in ts]
        dt = _t.perf_counter() - t0
        total, horizon = sum(out), tick[0]
        self.assertLessEqual(total, 50 + 100 * horizon + 1e-6)
        self.assertGreaterEqual(total, 100 * horizon - 100)    # not starving under contention
        print("\nload thr: %d calls in %.2fs, allowed %d of bound %.1f" % (n_thr * per, dt, total, 50 + 100 * horizon))


if __name__ == "__main__":
    unittest.main()
