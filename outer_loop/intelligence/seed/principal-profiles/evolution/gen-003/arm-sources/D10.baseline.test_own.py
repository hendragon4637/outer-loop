import itertools
import random
import threading
import unittest

from sessions import SessionStore


class Clock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


def make(ttl=60, grace=5, max_age=3600):
    clock = Clock(1000.0)
    n = itertools.count(1)
    calls = []

    def new_token():
        calls.append(1)
        return "tok%d" % next(n)

    return SessionStore(clock, ttl, grace, max_age, new_token), clock, calls


class R1R2Login(unittest.TestCase):
    def test_login_validate(self):
        s, c, calls = make()
        t = s.login("alice")
        self.assertEqual(len(calls), 1)
        self.assertEqual(s.validate(t), "alice")

    def test_login_bad_user(self):
        s, _, calls = make()
        for bad in ("", None, b"a", 1, ["a"]):
            with self.assertRaises(ValueError):
                s.login(bad)
        self.assertEqual(calls, [])  # new_token only for issued tokens

    def test_several_sessions_same_user(self):
        s, _, _ = make()
        a, b = s.login("u"), s.login("u")
        self.assertNotEqual(a, b)
        self.assertEqual(s.validate(a), "u")
        self.assertEqual(s.validate(b), "u")

    def test_expiry_boundary(self):
        s, c, _ = make(ttl=60)
        t = s.login("u")
        c.t = 1059.999
        self.assertEqual(s.validate(t), "u")
        c.t = 1060
        self.assertIsNone(s.validate(t))

    def test_validate_does_not_mutate(self):
        s, c, calls = make()
        t = s.login("u")
        c.t = 5000
        self.assertIsNone(s.validate(t))
        c.t = 1000
        self.assertEqual(s.validate(t), "u")  # expiry seen by validate did not destroy
        self.assertEqual(len(calls), 1)

    def test_default_token_and_clock(self):
        s = SessionStore()
        t = s.login("u")
        self.assertEqual(len(t), 32)
        self.assertEqual(s.validate(t), "u")
        self.assertNotEqual(t, s.login("u"))


class R3Renew(unittest.TestCase):
    def test_rotate(self):
        s, c, calls = make()
        t1 = s.login("u")
        c.t = 1010
        t2 = s.renew(t1)
        self.assertEqual(t2, "tok2")
        self.assertEqual(s.validate(t2), "u")
        self.assertEqual(len(calls), 2)

    def test_expires_extended_by_ttl(self):
        s, c, _ = make(ttl=60)
        t1 = s.login("u")
        c.t = 1050
        t2 = s.renew(t1)
        c.t = 1109
        self.assertEqual(s.validate(t2), "u")
        c.t = 1110
        self.assertIsNone(s.validate(t2))

    def test_max_age_caps_expiry(self):
        s, c, _ = make(ttl=60, max_age=100)
        t = s.login("u")
        c.t = 1050
        t = s.renew(t)
        c.t = 1099
        self.assertEqual(s.validate(t), "u")
        c.t = 1100  # born + max_age
        self.assertIsNone(s.validate(t))

    def test_renew_past_max_age_destroys(self):
        s, c, calls = make(ttl=60, max_age=100)
        t = s.login("u")
        c.t = 1050
        t = s.renew(t)  # expires 1100
        c.t = 1100
        self.assertIsNone(s.renew(t))
        c.t = 1000
        self.assertIsNone(s.validate(t))  # destroyed, not merely expired
        self.assertEqual(len(calls), 2)

    def test_renew_expired_destroys_and_calls_no_new_token(self):
        s, c, calls = make(ttl=60)
        t = s.login("u")
        c.t = 1060
        self.assertIsNone(s.renew(t))
        c.t = 1000
        self.assertIsNone(s.renew(t))
        self.assertEqual(len(calls), 1)

    def test_unknown_token(self):
        s, _, calls = make()
        self.assertIsNone(s.renew("nope"))
        self.assertEqual(calls, [])


class E1Regression(unittest.TestCase):
    def test_previous_token_never_validates_at_any_instant(self):
        s, c, _ = make(grace=5)
        t1 = s.login("u")
        c.t = 1010
        t2 = s.renew(t1)
        for dt in (0, 0.001, 2, 4.999, 5, 6, 30):
            c.t = 1010 + dt
            self.assertIsNone(s.validate(t1), dt)
            if dt < 50:
                self.assertEqual(s.validate(t2), "u")

    def test_old_token_renew_never_rotates_twice(self):
        s, c, calls = make(grace=5)
        t1 = s.login("u")
        c.t = 1010
        t2 = s.renew(t1)
        n = len(calls)
        for _ in range(5):
            self.assertEqual(s.renew(t1), t2)
        self.assertEqual(len(calls), n)
        self.assertEqual(s.validate(t2), "u")

    def test_two_sequential_renews_same_token_rotate_once(self):
        s, c, calls = make()
        t1 = s.login("u")
        a, b = s.renew(t1), s.renew(t1)
        self.assertEqual(a, b)
        self.assertEqual(len(calls), 2)


class E2StateTransitions(unittest.TestCase):
    def test_expired_cannot_validate_or_renew_by_either_token(self):
        s, c, calls = make(ttl=60, grace=5)
        t1 = s.login("u")
        c.t = 1002
        t2 = s.renew(t1)  # expires 1062
        c.t = 1062
        self.assertIsNone(s.validate(t2))
        self.assertIsNone(s.validate(t1))
        self.assertIsNone(s.renew(t1))  # previous token, inside grace? 1062 >= 1002+5, but expiry wins
        self.assertIsNone(s.renew(t2))
        self.assertEqual(len(calls), 2)

    def test_expired_previous_inside_grace_is_refused(self):
        s, c, _ = make(ttl=3, grace=5)
        t1 = s.login("u")
        c.t = 1002
        t2 = s.renew(t1)  # expires 1005, grace until 1007
        c.t = 1005
        self.assertIsNone(s.renew(t1))
        c.t = 1000
        self.assertIsNone(s.validate(t2))  # destroyed by that call

    def test_destroyed_never_comes_back(self):
        s, c, _ = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        c.t = 1006
        self.assertIsNone(s.renew(t1))  # reuse -> destroyed
        for tok in (t1, t2):
            self.assertIsNone(s.validate(tok))
            self.assertIsNone(s.renew(tok))
        c.t = 1000
        for tok in (t1, t2):
            self.assertIsNone(s.validate(tok))
            self.assertIsNone(s.renew(tok))

    def test_revoked_never_comes_back(self):
        s, c, _ = make()
        t1 = s.login("u")
        t2 = s.renew(t1)
        self.assertEqual(s.revoke_user("u"), 1)
        for tok in (t1, t2):
            self.assertIsNone(s.validate(tok))
            self.assertIsNone(s.renew(tok))

    def test_replaced_token_is_unknown(self):
        s, c, calls = make(grace=5)
        t1 = s.login("u")
        t2 = s.renew(t1)
        t3 = s.renew(t2)
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.validate(t1))
        self.assertEqual(s.validate(t3), "u")  # old unknown token did not destroy the session
        self.assertEqual(s.renew(t2), t3)  # t2 is previous: retry
        self.assertEqual(len(calls), 3)

    def test_restarted_store_knows_nothing(self):
        s, _, _ = make()
        t = s.login("u")
        s2, _, _ = make()
        self.assertIsNone(s2.validate(t.replace("tok1", "tok9")))
        s3 = SessionStore()
        self.assertIsNone(s3.validate(t))
        self.assertIsNone(s3.renew(t))


class E3UntrustedInput(unittest.TestCase):
    BAD = [None, b"tok1", 1, 1.5, True, [], ["tok1"], {}, ("tok1",), "", object(), {"a": 1}]

    def test_bad_tokens_never_raise(self):
        s, _, calls = make()
        s.login("u")
        for bad in self.BAD:
            self.assertIsNone(s.validate(bad))
            self.assertIsNone(s.renew(bad))
        self.assertEqual(len(calls), 1)

    def test_exact_match_only(self):
        s, _, _ = make()
        t = s.login("u")
        for v in (t.upper(), " " + t, t + " ", t + "\n", t[:-1], t + "x", t[1:], "x" + t, t.title()):
            self.assertIsNone(s.validate(v), v)
            self.assertIsNone(s.renew(v), v)
        self.assertEqual(s.validate(t), "u")

    def test_str_subclass_forgery_rejected(self):
        class Liar(str):
            def __eq__(self, o):
                return True

            def __hash__(self):
                return hash("tok1")

        s, _, _ = make()
        s.login("u")
        self.assertIsNone(s.validate(Liar("tok1")))
        self.assertIsNone(s.renew(Liar("tok1")))

    def test_sessions_isolated_same_user(self):
        s, c, _ = make(grace=5)
        a, b = s.login("u"), s.login("u")
        a2 = s.renew(a)
        c.t = 1006
        self.assertIsNone(s.renew(a))  # reuse destroys only a's session
        self.assertIsNone(s.validate(a2))
        self.assertEqual(s.validate(b), "u")
        b2 = s.renew(b)
        self.assertEqual(s.validate(b2), "u")

    def test_user_names_exact(self):
        s, _, _ = make()
        ta, tA = s.login("a"), s.login("A")
        self.assertEqual(s.validate(ta), "a")
        self.assertEqual(s.validate(tA), "A")
        self.assertEqual(s.revoke_user("a"), 1)
        self.assertIsNone(s.validate(ta))
        self.assertEqual(s.validate(tA), "A")
        self.assertEqual(s.revoke_user("a "), 0)
        self.assertEqual(s.validate(tA), "A")

    def test_revoke_bad_user(self):
        s, _, _ = make()
        for bad in (None, "", b"a", 1, ["a"], object()):
            with self.assertRaises(ValueError):
                s.revoke_user(bad)

    def test_revoke_counts(self):
        s, _, _ = make()
        s.login("u")
        s.login("u")
        s.login("v")
        self.assertEqual(s.revoke_user("u"), 2)
        self.assertEqual(s.revoke_user("u"), 0)
        self.assertEqual(s.revoke_user("nobody"), 0)


class E4Grace(unittest.TestCase):
    def test_retry_in_grace_returns_current_no_rotation_no_extension(self):
        s, c, calls = make(ttl=60, grace=5)
        t1 = s.login("u")
        c.t = 1010
        t2 = s.renew(t1)  # expires 1070
        c.t = 1014.999
        self.assertEqual(s.renew(t1), t2)
        self.assertEqual(len(calls), 2)
        c.t = 1069.999
        self.assertEqual(s.validate(t2), "u")
        c.t = 1070
        self.assertIsNone(s.validate(t2))  # not extended by the retry

    def test_grace_boundary_is_reuse(self):
        s, c, _ = make(grace=5)
        t1 = s.login("u")
        c.t = 1010
        t2 = s.renew(t1)
        c.t = 1015
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.validate(t2))
        self.assertIsNone(s.renew(t2))

    def test_retries_do_not_extend_grace(self):
        s, c, _ = make(grace=5)
        t1 = s.login("u")
        c.t = 1010
        t2 = s.renew(t1)
        for t in (1012, 1014, 1014.9):
            c.t = t
            self.assertEqual(s.renew(t1), t2)
        c.t = 1015
        self.assertIsNone(s.renew(t1))

    def test_grace_after_second_rotation_counts_from_latest(self):
        s, c, _ = make(grace=5)
        t1 = s.login("u")
        c.t = 1010
        t2 = s.renew(t1)
        c.t = 1020
        t3 = s.renew(t2)
        c.t = 1024
        self.assertEqual(s.renew(t2), t3)
        self.assertIsNone(s.validate(t2))

    def test_new_token_failure_leaves_state(self):
        c = Clock(0)
        bad = []

        def nt(_n=itertools.count(1)):
            if bad:
                raise RuntimeError("boom")
            return "t%d" % next(_n)

        s = SessionStore(c, new_token=nt)
        t1 = s.login("u")
        bad.append(1)
        with self.assertRaises(RuntimeError):
            s.renew(t1)
        self.assertEqual(s.validate(t1), "u")

    def test_bad_new_token_values_rejected(self):
        for val in ("", None, b"x", 5):
            s = SessionStore(Clock(0), new_token=lambda v=val: v)
            with self.assertRaises(RuntimeError):
                s.login("u")
        s = SessionStore(Clock(0), new_token=lambda: "same")
        s.login("u")
        with self.assertRaises(RuntimeError):
            s.login("v")  # duplicate must not hijack
        self.assertEqual(s.validate("same"), "u")


class R5Concurrency(unittest.TestCase):
    def _hammer(self, fn, n=48):
        barrier = threading.Barrier(n)
        out = [None] * n
        errs = []

        def w(i):
            try:
                barrier.wait()
                out[i] = fn(i)
            except Exception as e:  # pragma: no cover
                errs.append(e)

        ts = [threading.Thread(target=w, args=(i,)) for i in range(n)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        return out

    def test_simultaneous_renew_rotates_once(self):
        for _ in range(30):
            s, c, calls = make(grace=5)
            t1 = s.login("u")
            out = self._hammer(lambda i: s.renew(t1))
            self.assertEqual(set(out), {"tok2"})  # one rotation, others got the retry answer
            self.assertEqual(len(calls), 2)
            self.assertEqual(s.validate("tok2"), "u")
            self.assertIsNone(s.validate(t1))

    def test_simultaneous_renew_with_zero_grace_destroys_cleanly(self):
        # grace=0: any second use of the old token is theft; must never yield two live tokens
        for _ in range(30):
            s, c, calls = make(grace=0)
            t1 = s.login("u")
            out = self._hammer(lambda i: s.renew(t1))
            winners = [o for o in out if o is not None]
            self.assertEqual(len(winners), 1)
            self.assertEqual(len(calls), 2)
            # loser(s) treated the old token as reuse and destroyed the session, or ran first
            self.assertIsNone(s.validate("tok2"))  # 47 losers replayed the old token: theft, destroyed
            self.assertIsNone(s.validate(t1))

    def test_mixed_ops_threads(self):
        s = SessionStore()
        toks = [s.login("u%d" % (i % 4)) for i in range(16)]

        def run(i):
            t = toks[i % 16]
            for _ in range(200):
                n = s.renew(t)
                if n:
                    t = n
                s.validate(t)
                if i % 16 == 0:
                    s.revoke_user("u0")
                    s.login("u0")
            return 1

        self._hammer(run, n=32)


class Invariants(unittest.TestCase):
    def test_random_sequences(self):
        for seed in range(60):
            rnd = random.Random(seed)
            clock = Clock(0.0)
            n = itertools.count()
            s = SessionStore(clock, ttl=rnd.choice([3, 10]), grace=rnd.choice([0, 2, 5]),
                             max_age=rnd.choice([12, 40]), new_token=lambda: "t%d" % next(n))
            sess_of = {}   # token -> sid
            latest = {}    # sid -> latest issued token
            dead = set()   # sids once observed fully dead (must stay dead)
            sid = itertools.count()
            for _ in range(250):
                op = rnd.choice(["login", "renew", "renew", "tick", "revoke", "validate"])
                toks = list(sess_of)
                if op == "login":
                    t = s.login(rnd.choice("abc"))
                    k = next(sid)
                    sess_of[t] = k
                    latest[k] = t
                elif op == "tick":
                    clock.t += rnd.choice([0, 1, 2, 5, 9])
                elif op == "revoke":
                    s.revoke_user(rnd.choice("abc"))
                elif toks:
                    t = rnd.choice(toks)
                    if op == "renew":
                        r = s.renew(t)
                        if r is not None:
                            k = sess_of[t]
                            if r not in sess_of:
                                sess_of[r] = k
                            latest[k] = r
                    else:
                        s.validate(t)
                # invariants
                live = {}
                for t, k in sess_of.items():
                    u = s.validate(t)
                    if u is not None:
                        self.assertEqual(t, latest[k], (seed, "stale token validates"))
                        self.assertNotIn(k, live)
                        live[k] = t
                        self.assertNotIn(k, dead, (seed, "resurrected"))
                dead.update(k for k in latest if k not in live)  # clock only moves forward: no token now means dead for good
            # a session with no valid token and renew refusing everything stays dead
            for t, k in sess_of.items():
                if s.renew(t) is None and t == latest[k]:
                    self.assertIsNone(s.validate(t))


if __name__ == "__main__":
    unittest.main()
