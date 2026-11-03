import threading
import time
import unittest

from sessions import SessionStore


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, d):
        self.t += d


class Tok:
    """Deterministic unique tokens; counts calls."""

    def __init__(self):
        self.n = 0
        self._l = threading.Lock()

    def __call__(self):
        with self._l:
            self.n += 1
            return "tok%04d" % self.n


def make(**kw):
    c, t = Clock(), Tok()
    kw.setdefault("clock", c)
    kw.setdefault("new_token", t)
    return SessionStore(**kw), c, t


class R1Login(unittest.TestCase):
    def test_login_returns_token_valid_for_user(self):
        s, c, t = make()
        tok = s.login("alice")
        self.assertIsInstance(tok, str)
        self.assertEqual(s.validate(tok), "alice")
        self.assertEqual(t.n, 1)

    def test_login_rejects_bad_user(self):
        s, c, t = make()
        for bad in ("", None, 5, b"a", ["a"]):
            with self.assertRaises(ValueError):
                s.login(bad)
        self.assertEqual(t.n, 0)

    def test_default_token_is_hex32_and_unique(self):
        s = SessionStore()
        a, b = s.login("u"), s.login("u")
        self.assertNotEqual(a, b)
        self.assertEqual(len(a), 32)
        int(a, 16)

    def test_expires_at_born_plus_ttl(self):
        s, c, t = make(ttl=60)
        tok = s.login("u")
        c.advance(59.999)
        self.assertEqual(s.validate(tok), "u")
        c.advance(0.001)
        self.assertIsNone(s.validate(tok))

    def test_several_sessions_per_user(self):
        s, c, t = make()
        a, b = s.login("u"), s.login("u")
        self.assertEqual(s.validate(a), "u")
        self.assertEqual(s.validate(b), "u")


class R2Validate(unittest.TestCase):
    def test_unknown_returns_none(self):
        s, c, t = make()
        self.assertIsNone(s.validate("nope"))

    def test_max_age_cuts_off(self):
        s, c, t = make(ttl=60, max_age=100)
        tok = s.login("u")
        c.advance(50)
        tok = s.renew(tok)  # expires = min(110, 100) = 100
        c.advance(49)
        self.assertEqual(s.validate(tok), "u")
        c.advance(1)  # clock = born + 100
        self.assertIsNone(s.validate(tok))

    def test_validate_does_not_change_state(self):
        s, c, t = make(ttl=60)
        tok = s.login("u")
        c.advance(30)
        for _ in range(5):
            self.assertEqual(s.validate(tok), "u")
        c.advance(30)  # validate must not have extended expiry
        self.assertIsNone(s.validate(tok))
        self.assertEqual(t.n, 1)


class R3Renew(unittest.TestCase):
    def test_rotation(self):
        s, c, t = make(ttl=60)
        t1 = s.login("u")
        c.advance(10)
        t2 = s.renew(t1)
        self.assertNotEqual(t1, t2)
        self.assertEqual(t.n, 2)
        self.assertEqual(s.validate(t2), "u")
        self.assertIsNone(s.validate(t1))
        c.advance(59.9)  # t2 expires at 10 + 60 = 70
        self.assertEqual(s.validate(t2), "u")
        c.advance(0.1)
        self.assertIsNone(s.validate(t2))

    def test_renew_capped_by_max_age(self):
        s, c, t = make(ttl=60, max_age=100)
        t1 = s.login("u")
        c.advance(59)
        t2 = s.renew(t1)
        c.advance(40)  # 99, uncapped would be valid to 119
        t3 = s.renew(t2)
        c.advance(0.9)
        self.assertEqual(s.validate(t3), "u")
        c.advance(0.1)
        self.assertIsNone(s.validate(t3))

    def test_expired_current_renew_none_and_destroys(self):
        s, c, t = make(ttl=60)
        t1 = s.login("u")
        c.advance(60)
        self.assertIsNone(s.renew(t1))
        c.t = 1000.0  # clock back: only destruction can explain None now
        self.assertIsNone(s.validate(t1))
        self.assertIsNone(s.renew(t1))
        self.assertEqual(t.n, 1)

    def test_past_max_age_renew_none(self):
        s, c, t = make(ttl=60, max_age=100)
        t1 = s.login("u")
        c.advance(50)
        t2 = s.renew(t1)
        c.advance(50)
        self.assertIsNone(s.renew(t2))

    def test_unknown_renew_none(self):
        s, c, t = make()
        self.assertIsNone(s.renew("nope"))
        self.assertEqual(t.n, 0)

    def test_only_one_previous_remembered(self):
        s, c, t = make()
        t1 = s.login("u")
        t2 = s.renew(t1)
        t3 = s.renew(t2)
        self.assertIsNone(s.renew(t1))  # older than previous: unknown
        self.assertEqual(s.validate(t3), "u")


class R4Revoke(unittest.TestCase):
    def test_revoke_counts_and_kills_all_tokens(self):
        s, c, t = make()
        a = s.login("u")
        b = s.login("u")
        b2 = s.renew(b)
        other = s.login("v")
        self.assertEqual(s.revoke_user("u"), 2)
        for tok in (a, b, b2):
            self.assertIsNone(s.validate(tok))
        self.assertEqual(s.validate(other), "v")
        self.assertEqual(s.revoke_user("u"), 0)
        self.assertEqual(s.revoke_user("nobody"), 0)


class SlowTok(Tok):
    """Yields between the renew check and the state change."""

    def __call__(self):
        time.sleep(0.002)
        return Tok.__call__(self)


def slow_clock(c):
    """Clock that yields inside the critical section to widen race windows."""
    def f():
        v = c()
        time.sleep(0.002)
        return v
    return f


class R5Concurrency(unittest.TestCase):
    def test_same_token_rotates_once(self):
        c, t = Clock(), SlowTok()
        s = SessionStore(clock=slow_clock(c), new_token=t)
        t1 = s.login("u")
        n = 16
        bar = threading.Barrier(n)
        out = []

        def work():
            bar.wait()
            out.append(s.renew(t1))

        th = [threading.Thread(target=work) for _ in range(n)]
        [x.start() for x in th]
        [x.join() for x in th]
        self.assertEqual(t.n, 2)  # login + exactly one rotation
        self.assertEqual(len(set(out)), 1)  # losers get the same current token back (E4 retry)
        self.assertIsNotNone(out[0])
        self.assertEqual(s.validate(out[0]), "u")

    def test_parallel_logins_and_revoke_consistent(self):
        s, c, t = make()
        toks = []

        def work(i):
            toks.append(s.login("u"))

        th = [threading.Thread(target=work, args=(i,)) for i in range(20)]
        [x.start() for x in th]
        [x.join() for x in th]
        self.assertEqual(len(set(toks)), 20)
        self.assertEqual(s.revoke_user("u"), 20)


class E1Regression(unittest.TestCase):
    def test_previous_never_validates(self):
        s, c, t = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        self.assertIsNone(s.validate(t1))        # same instant
        c.advance(4.999)
        self.assertIsNone(s.validate(t1))        # inside grace
        self.assertEqual(s.renew(t1), t2)
        self.assertIsNone(s.validate(t1))
        c.advance(0.001)
        self.assertIsNone(s.validate(t1))        # after grace
        self.assertIsNone(s.renew(t1))           # reuse destroys the session
        self.assertIsNone(s.validate(t1))
        self.assertIsNone(s.validate(t2))

    def test_renew_previous_never_rotates(self):
        s, c, t = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        n = t.n
        for _ in range(3):
            c.advance(1)
            s.renew(t1)
        self.assertEqual(t.n, n)
        self.assertEqual(s.validate(t2), "u")


class E2StateTransitions(unittest.TestCase):
    def test_expired_blocks_current_and_previous(self):
        s, c, t = make(ttl=60, grace=100)
        t1 = s.login("u")
        c.advance(10)
        t2 = s.renew(t1)       # expires 70, grace still open at 70
        c.advance(60)
        self.assertIsNone(s.validate(t2))
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.renew(t2))
        c.t = 1000.0
        self.assertIsNone(s.validate(t2))  # destroyed, not merely expired

    def test_expired_previous_renew_destroys(self):
        s, c, t = make(ttl=60, grace=100)
        t1 = s.login("u")
        t2 = s.renew(t1)
        c.advance(60)
        self.assertIsNone(s.renew(t1))
        c.t = 1000.0
        self.assertIsNone(s.validate(t2))
        self.assertIsNone(s.renew(t2))

    def test_reuse_destroys_and_cannot_return(self):
        s, c, t = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        c.advance(5)
        self.assertIsNone(s.renew(t1))
        for tok in (t1, t2):
            self.assertIsNone(s.validate(tok))
            self.assertIsNone(s.renew(tok))
        c.t = 1000.0
        self.assertIsNone(s.validate(t2))
        self.assertEqual(s.revoke_user("u"), 0)

    def test_revoke_destroys_previous_too(self):
        s, c, t = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        self.assertEqual(s.revoke_user("u"), 1)
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.renew(t2))
        self.assertIsNone(s.validate(t2))

    def test_replaced_token_unknown_and_harmless(self):
        s, c, t = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        t3 = s.renew(t2)
        n = t.n
        self.assertIsNone(s.renew(t1))
        self.assertEqual(t.n, n)
        self.assertEqual(s.validate(t3), "u")   # live session not destroyed
        self.assertEqual(s.renew(t2), t3)       # previous still gets retry

    def test_restart_knows_nothing(self):
        s, c, t = make()
        tok = s.login("u")
        s2, c2, t2 = make()
        self.assertIsNone(s2.validate(tok))
        self.assertIsNone(s2.renew(tok))


class E3UntrustedInput(unittest.TestCase):
    def test_bad_token_types(self):
        s, c, t = make()
        s.login("u")
        class Liar(str):
            def __eq__(self, o):
                return True
            def __hash__(self):
                return hash("tok0001")
        for bad in (None, b"tok0001", 1, 1.5, ["tok0001"], {"a": 1}, (), "", object(), True, Liar("tok0001")):
            self.assertIsNone(s.validate(bad), repr(bad))
            self.assertIsNone(s.renew(bad), repr(bad))
        self.assertEqual(t.n, 1)

    def test_exact_match_only(self):
        s, c, t = make()
        tok = s.login("u")
        for v in (tok.upper(), " " + tok, tok + " ", tok + "x", tok[:-1], tok + "\n", tok + "\x00"):
            self.assertIsNone(s.validate(v), repr(v))
            self.assertIsNone(s.renew(v), repr(v))
        self.assertEqual(s.validate(tok), "u")

    def test_sessions_of_same_user_isolated(self):
        s, c, t = make(grace=5)
        a, b = s.login("u"), s.login("u")
        a2 = s.renew(a)
        self.assertEqual(s.validate(b), "u")
        c.advance(5)
        self.assertIsNone(s.renew(a))            # reuse destroys a's session only
        self.assertEqual(s.validate(b), "u")
        b2 = s.renew(b)
        self.assertEqual(s.validate(b2), "u")
        self.assertIsNone(s.validate(a2))

    def test_users_exact(self):
        s, c, t = make()
        a, A = s.login("a"), s.login("A")
        self.assertEqual(s.validate(a), "a")
        self.assertEqual(s.validate(A), "A")
        self.assertEqual(s.revoke_user("a"), 1)
        self.assertEqual(s.validate(A), "A")
        self.assertEqual(s.revoke_user("a "), 0)

    def test_revoke_bad_user(self):
        s, c, t = make()
        s.login("u")
        for bad in ("", None, 5, b"u", ["u"]):
            with self.assertRaises(ValueError):
                s.revoke_user(bad)

    def test_bad_new_token_refused_without_state_change(self):
        vals = iter(["x", "x", 7])
        s, c, t = make(new_token=lambda: next(vals))
        tok = s.login("u")
        with self.assertRaises(RuntimeError):
            s.login("v")                 # duplicate token
        with self.assertRaises(RuntimeError):
            s.renew(tok)                 # non-str token
        self.assertEqual(s.validate(tok), "u")


class E4GraceAndReuse(unittest.TestCase):
    def test_retry_inside_grace_returns_current_no_rotation(self):
        s, c, t = make(ttl=60, grace=5)
        t1 = s.login("u")
        c.advance(10)
        t2 = s.renew(t1)
        n = t.n
        c.advance(4.999)
        self.assertEqual(s.renew(t1), t2)
        self.assertEqual(s.renew(t1), t2)
        self.assertEqual(t.n, n)
        self.assertEqual(s.validate(t2), "u")
        c.t = 1000.0 + 10 + 59.9              # expires unchanged: 70
        self.assertEqual(s.validate(t2), "u")
        c.t = 1000.0 + 70
        self.assertIsNone(s.validate(t2))

    def test_grace_boundary_is_reuse(self):
        s, c, t = make(ttl=60, grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        c.advance(5)                          # clock == rotated_at + grace
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.validate(t2))     # current destroyed too

    def test_grace_zero_always_reuse(self):
        s, c, t = make(grace=0)
        t1 = s.login("u")
        t2 = s.renew(t1)
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.validate(t2))

    def test_reuse_after_grace_destroys_then_nothing_works(self):
        s, c, t = make(ttl=60, grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        c.advance(6)
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.renew(t2))
        self.assertEqual(t.n, 2)

    def test_past_max_age_previous_in_grace(self):
        s, c, t = make(ttl=60, grace=10, max_age=100)
        t1 = s.login("u")
        c.advance(95)
        t2 = s.renew(t1)                      # expires 100
        c.advance(5)                          # 100 == max_age, still inside grace
        self.assertIsNone(s.renew(t1))
        c.t = 1000.0
        self.assertIsNone(s.validate(t2))     # destroyed

    def test_retry_then_normal_renew(self):
        s, c, t = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        c.advance(1)
        self.assertEqual(s.renew(t1), t2)
        t3 = s.renew(t2)
        self.assertNotEqual(t3, t2)
        self.assertEqual(t.n, 3)
        self.assertIsNone(s.renew(t1))        # replaced: unknown
        self.assertEqual(s.validate(t3), "u")
        c.advance(1)
        self.assertEqual(s.renew(t2), t3)     # t2 is now previous, grace from its rotation

    def test_concurrent_current_and_previous(self):
        c, t = Clock(), SlowTok()
        s = SessionStore(clock=slow_clock(c), new_token=t, grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        res = {}
        bar = threading.Barrier(2)

        def a():
            bar.wait()
            res["cur"] = s.renew(t2)

        def b():
            bar.wait()
            res["prev"] = s.renew(t1)

        th = [threading.Thread(target=a), threading.Thread(target=b)]
        [x.start() for x in th]
        [x.join() for x in th]
        self.assertIsNotNone(res["cur"])
        self.assertIn(res["prev"], (t2, None))   # retry before or replaced after
        self.assertEqual(s.validate(res["cur"]), "u")
        self.assertEqual(t.n, 3)


class MaxAgeAndRevokeCount(unittest.TestCase):
    def test_max_age_below_ttl_applies_at_login(self):
        s, c, t = make(ttl=60, max_age=30)
        tok = s.login("u")
        c.advance(29.9)
        self.assertEqual(s.validate(tok), "u")
        c.advance(0.1)
        self.assertIsNone(s.validate(tok))

    def test_revoke_counts_only_live_sessions_and_clears_expired(self):
        s, c, t = make(ttl=60, max_age=3600)
        old = s.login("u")
        c.advance(50)
        live = s.login("u")
        c.advance(20)                    # old expired (60), live valid until 110
        self.assertEqual(s.revoke_user("u"), 1)
        c.t = 1000.0
        self.assertIsNone(s.validate(old))
        self.assertIsNone(s.validate(live))


if __name__ == "__main__":
    unittest.main()
