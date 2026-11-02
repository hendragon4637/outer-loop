"""FROZEN acceptance tests for D-software_engineering-06-h2 (rate limiter v2). Author: test_author role.
Run with cwd = the arm directory containing ratelimit.py. One check per class (G_*). Time and rates use binary-exact numbers."""
import math
import threading
import unittest

from ratelimit import RateLimiter


class Clock:
    def __init__(self, t=0):
        self.t = t

    def __call__(self):
        return self.t


def lim(rate=1, burst=4, **kw):
    c = Clock(100)
    return RateLimiter(rate, burst, clock=c, **kw), c


class G_bucket(unittest.TestCase):
    def test_starts_full_exact_cost_is_enough_and_denial_costs_nothing(self):
        l, c = lim(rate=1, burst=4)
        self.assertEqual([l.allow("p")[0] for _ in range(4)], [True] * 4)
        self.assertEqual(l.allow("p"), (False, 1.0))
        self.assertEqual(l.allow("p"), (False, 1.0))  # denials did not push the bucket negative
        c.t += 1
        self.assertEqual(l.allow("p"), (True, 0.0))
        self.assertEqual(l.allow("p"), (False, 1.0))

    def test_retry_after_is_the_exact_wait_for_the_missing_tokens_and_waiting_that_long_works(self):
        l, c = lim(rate=2, burst=4)
        self.assertEqual(l.allow("p", cost=4), (True, 0.0))
        self.assertEqual(l.allow("p", cost=3), (False, 1.5))
        c.t += 0.5  # 1 token
        self.assertEqual(l.allow("p", cost=3), (False, 1.0))
        c.t += 1.0  # 3 tokens
        self.assertEqual(l.allow("p", cost=3), (True, 0.0))

    def test_refill_is_capped_at_burst_and_fractional_costs_work(self):
        l, c = lim(rate=1, burst=2)
        c.t += 1000
        self.assertEqual([l.allow("p")[0] for _ in range(3)], [True, True, False])
        c.t += 100
        self.assertEqual(l.allow("p", cost=0.5), (True, 0.0))
        self.assertEqual(l.allow("p", cost=1.5), (True, 0.0))
        self.assertEqual(l.allow("p", cost=0.25), (False, 0.25))

    def test_a_clock_that_goes_backwards_gives_no_credit_and_never_moves_the_reference_back(self):
        l, c = lim(rate=1, burst=2)
        l.allow("p", cost=2)
        c.t -= 50
        self.assertEqual(l.allow("p"), (False, 1.0))
        c.t += 50  # back to the original reading: still no time has passed since the drain
        self.assertEqual(l.allow("p"), (False, 1.0))
        c.t += 1
        self.assertEqual(l.allow("p"), (True, 0.0))

    def test_cost_larger_than_burst_is_never_satisfiable_and_changes_nothing(self):
        l, c = lim(rate=1, burst=3)
        self.assertEqual(l.allow("p", cost=3.5), (False, math.inf))
        self.assertEqual(l.allow("p", cost=100), (False, math.inf))
        self.assertEqual(l.allow("p", cost=3), (True, 0.0))  # bucket was still full
        self.assertEqual(l.allow("p", cost=3), (False, 3.0))
        self.assertEqual(l.allow("p", cost=3), (False, 3.0))


class G_validation(unittest.TestCase):
    def test_bad_costs_raise_and_change_no_state(self):
        l, c = lim(rate=1, burst=2)
        for bad in (0, -1, -0.5, float("nan"), float("inf"), -float("inf"), True, False, "1", None, [1], 1 + 0j):
            with self.assertRaises(ValueError, msg=repr(bad)):
                l.allow("p", cost=bad)
        self.assertEqual([l.allow("p")[0] for _ in range(3)], [True, True, False])

    def test_bad_peer_raises(self):
        l, c = lim()
        for bad in ("", None, 5, b"x", ["a"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                l.allow(bad)

    def test_bad_construction_raises(self):
        for kw in (dict(rate=0, burst=1), dict(rate=-1, burst=1), dict(rate=1, burst=0), dict(rate=1, burst=-2),
                   dict(rate=1, burst=1, strikes=-1), dict(rate=1, burst=1, penalty_seconds=-1)):
            with self.assertRaises(ValueError, msg=repr(kw)):
                RateLimiter(clock=Clock(), **kw)
        RateLimiter(1, 1, clock=Clock(), strikes=0, penalty_seconds=0)  # the minimum valid configuration

    def test_value_errors_do_not_count_as_strikes(self):
        l, c = lim(rate=1, burst=1, strikes=2, penalty_seconds=10)
        l.allow("p")
        self.assertEqual(l.allow("p")[0], False)  # strike 1
        for _ in range(5):
            with self.assertRaises(ValueError):
                l.allow("p", cost=-1)
        self.assertEqual(l.allow("p"), (False, 1.0))  # strike 2 -> penalty starts, this call still returns the normal denial
        self.assertEqual(l.allow("p"), (False, 10.0))


class G_identity(unittest.TestCase):
    def test_untrusted_peer_cannot_choose_its_identity_by_header(self):
        l, c = lim(rate=1, burst=2, trusted_proxies={"10.0.0.1"})
        results = [l.allow("6.6.6.6", {"X-Forwarded-For": f"1.1.1.{i}"})[0] for i in range(5)]
        self.assertEqual(results, [True, True, False, False, False])
        self.assertEqual(l.allow("6.6.6.6", {"X-Forwarded-For": "10.0.0.1"})[0], False)

    def test_trusted_peer_identity_is_the_rightmost_untrusted_entry(self):
        l, c = lim(rate=1, burst=1, trusted_proxies={"10.0.0.1", "10.0.0.2"})
        h = {"X-Forwarded-For": "7.7.7.7, 9.9.9.9, 10.0.0.2"}
        self.assertEqual(l.allow("10.0.0.1", h)[0], True)
        self.assertEqual(l.allow("10.0.0.1", h)[0], False)  # same client 9.9.9.9
        self.assertEqual(l.allow("9.9.9.9")[0], False)  # and it is the same bucket as a direct connection from 9.9.9.9
        self.assertEqual(l.allow("10.0.0.1", {"X-Forwarded-For": "8.8.8.8"})[0], True)  # another client
        self.assertEqual(l.allow("7.7.7.7")[0], True)  # the spoofable leftmost entry was never used

    def test_a_client_cannot_launder_itself_by_prepending_entries(self):
        l, c = lim(rate=1, burst=1, trusted_proxies={"10.0.0.1"})
        outs = [l.allow("10.0.0.1", {"X-Forwarded-For": f"{fake}, 5.5.5.5"})[0] for fake in ("a", "b", "c", "d")]
        self.assertEqual(outs, [True, False, False, False])

    def test_header_parsing_details(self):
        l, c = lim(rate=1, burst=1, trusted_proxies={"10.0.0.1"})
        self.assertEqual(l.allow("10.0.0.1", {"x-forwarded-for": "  3.3.3.3  ,, 10.0.0.1 ,"})[0], True)
        self.assertEqual(l.allow("3.3.3.3")[0], False)  # lower-case name, spaces, empty entries all handled
        self.assertEqual(l.allow("10.0.0.1", {"X-FORWARDED-FOR": "3.3.3.3"})[0], False)

    def test_fallback_to_the_peer_when_the_header_is_unusable(self):
        l, c = lim(rate=1, burst=1, trusted_proxies={"10.0.0.1", "10.0.0.2"})
        self.assertEqual(l.allow("10.0.0.1")[0], True)
        for h in (None, {}, {"X-Forwarded-For": ""}, {"X-Forwarded-For": " , "}, {"X-Forwarded-For": 5},
                  {"X-Forwarded-For": None}, {"X-Forwarded-For": "10.0.0.2, 10.0.0.1"}, {"Other": "1.2.3.4"}):
            self.assertEqual(l.allow("10.0.0.1", h)[0], False, repr(h))  # all land in the proxy's own bucket

    def test_proxy_clients_are_isolated_from_each_other_and_from_the_proxy(self):
        l, c = lim(rate=1, burst=2, trusted_proxies={"10.0.0.1"})
        for _ in range(2):
            self.assertEqual(l.allow("10.0.0.1", {"X-Forwarded-For": "1.1.1.1"})[0], True)
        self.assertEqual(l.allow("10.0.0.1", {"X-Forwarded-For": "1.1.1.1"})[0], False)
        self.assertEqual(l.allow("10.0.0.1", {"X-Forwarded-For": "2.2.2.2"})[0], True)
        self.assertEqual(l.allow("10.0.0.1")[0], True)  # the proxy's own identity is untouched


class G_penalty(unittest.TestCase):
    def make(self, **kw):
        l, c = lim(rate=1, burst=1, strikes=2, penalty_seconds=10, **kw)
        return l, c

    def test_consecutive_denials_start_the_penalty_with_exact_remaining_time_and_expiry(self):
        l, c = self.make()
        self.assertEqual(l.allow("p"), (True, 0.0))
        self.assertEqual(l.allow("p"), (False, 1.0))  # strike 1
        self.assertEqual(l.allow("p"), (False, 1.0))  # strike 2: still the normal denial; penalty runs to t0+10
        c.t += 3
        self.assertEqual(l.allow("p"), (False, 7.0))
        c.t += 6.5
        self.assertEqual(l.allow("p"), (False, 0.5))
        c.t += 0.5  # exactly penalty_until: over
        self.assertEqual(l.allow("p"), (True, 0.0))

    def test_penalty_calls_are_not_strikes_and_expiry_resets_the_count(self):
        l, c = self.make()
        l.allow("p")
        l.allow("p")
        l.allow("p")  # penalised until +10
        for _ in range(6):
            self.assertEqual(l.allow("p")[0], False)
        c.t += 10
        self.assertEqual(l.allow("p"), (True, 0.0))
        self.assertEqual(l.allow("p"), (False, 1.0))  # one fresh strike only
        c.t += 1
        self.assertEqual(l.allow("p"), (True, 0.0))  # so no new penalty yet

    def test_a_success_resets_the_strike_count(self):
        l, c = self.make()
        l.allow("p")
        self.assertEqual(l.allow("p")[0], False)  # strike 1
        c.t += 1
        self.assertEqual(l.allow("p")[0], True)  # reset
        self.assertEqual(l.allow("p")[0], False)  # strike 1 again
        c.t += 1
        self.assertEqual(l.allow("p")[0], True)

    def test_the_bucket_keeps_refilling_while_penalised(self):
        l, c = lim(rate=1, burst=3, strikes=2, penalty_seconds=2)
        self.assertEqual(l.allow("p", cost=3), (True, 0.0))
        self.assertEqual(l.allow("p")[0], False)
        self.assertEqual(l.allow("p")[0], False)  # penalised until +2
        c.t += 2
        self.assertEqual(l.allow("p", cost=2), (True, 0.0))  # two seconds of refill were not lost

    def test_impossible_costs_count_as_strikes_too(self):
        l, c = self.make()
        self.assertEqual(l.allow("p", cost=5), (False, math.inf))
        self.assertEqual(l.allow("p", cost=5), (False, math.inf))
        self.assertEqual(l.allow("p"), (False, 10.0))  # penalised even though the bucket is full

    def test_the_penalty_belongs_to_the_identity_not_to_the_proxy(self):
        l, c = lim(rate=1, burst=1, strikes=2, penalty_seconds=10, trusted_proxies={"10.0.0.1"})
        h = {"X-Forwarded-For": "5.5.5.5"}
        l.allow("10.0.0.1", h)
        l.allow("10.0.0.1", h)
        l.allow("10.0.0.1", h)  # 5.5.5.5 is now penalised
        self.assertEqual(l.allow("10.0.0.1", h), (False, 10.0))
        self.assertEqual(l.allow("10.0.0.1", {"X-Forwarded-For": "6.6.6.6"}), (True, 0.0))
        self.assertEqual(l.allow("10.0.0.1"), (True, 0.0))  # the proxy itself is fine
        self.assertEqual(l.allow("5.5.5.5"), (False, 10.0))  # a direct connection from the same address shares the penalty

    def test_strikes_zero_disables_the_penalty_and_zero_penalty_seconds_never_blocks(self):
        l, c = lim(rate=1, burst=1)
        l.allow("p")
        for _ in range(20):
            self.assertEqual(l.allow("p"), (False, 1.0))
        l2, c2 = lim(rate=1, burst=1, strikes=1, penalty_seconds=0)
        l2.allow("p")
        for _ in range(5):
            self.assertEqual(l2.allow("p"), (False, 1.0))
        c2.t += 1
        self.assertEqual(l2.allow("p"), (True, 0.0))

    def test_other_identities_are_not_affected_by_a_penalty(self):
        l, c = self.make()
        for _ in range(3):
            l.allow("bad")
        self.assertEqual(l.allow("bad")[0], False)
        self.assertEqual(l.allow("good"), (True, 0.0))


class G_concurrency_v2(unittest.TestCase):
    def run_threads(self, fn, n):
        out, lock = [], threading.Lock()

        def w(i):
            r = fn(i)
            with lock:
                out.append(r)

        ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        return out

    def test_exactly_burst_calls_are_allowed_under_contention_per_identity(self):
        l, c = lim(rate=1, burst=20, trusted_proxies={"10.0.0.1"})
        out = self.run_threads(lambda i: l.allow("10.0.0.1", {"X-Forwarded-For": f"9.9.9.{i % 2}"})[0], 80)
        self.assertEqual(sum(out), 40)  # two identities x burst 20
        out = self.run_threads(lambda i: l.allow("p")[0], 60)
        self.assertEqual(sum(out), 20)

    def test_penalty_threshold_is_exact_under_contention(self):
        l, c = lim(rate=1, burst=5, strikes=3, penalty_seconds=100)
        out = self.run_threads(lambda i: l.allow("p"), 20)
        self.assertEqual(sum(1 for ok, _ in out if ok), 5)
        denied = [r for ok, r in out if not ok]
        self.assertEqual(sorted(denied), [1.0] * 3 + [100.0] * 12)


if __name__ == "__main__":
    unittest.main()
