"""FROZEN acceptance tests for D-software_engineering-10-h2 (session renewal v2). Author: test_author role.
Run with cwd = the arm directory containing sessions.py. One check per class (G_*). Time uses integer steps."""
import re
import threading
import unittest

from sessions import SessionStore


class Clock:
    def __init__(self, t=1000):
        self.t = t

    def __call__(self):
        return self.t


class Factory:
    def __init__(self):
        self.n = 0
        self.lock = threading.Lock()

    def __call__(self):
        with self.lock:
            self.n += 1
            return f"tk{self.n}"


class Base(unittest.TestCase):
    def mk(self, **kw):
        self.c, self.f = Clock(), Factory()
        kw.setdefault("ttl", 60)
        kw.setdefault("grace", 5)
        kw.setdefault("max_age", 300)
        return SessionStore(clock=self.c, new_token=self.f, **kw)


class G_login_validate(Base):
    def test_login_issues_one_token_and_validate_returns_the_user(self):
        s = self.mk()
        t = s.login("alice")
        self.assertEqual((t, self.f.n), ("tk1", 1))
        self.assertEqual(s.validate(t), "alice")
        self.assertIsNone(s.validate("nope"))
        t2 = s.login("alice")
        self.assertEqual((t2, s.validate(t), s.validate(t2)), ("tk2", "alice", "alice"))  # several sessions per user

    def test_bad_users_raise_and_issue_no_token(self):
        s = self.mk()
        for bad in ("", None, 5, b"a", ["a"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.login(bad)
        self.assertEqual(self.f.n, 0)

    def test_default_tokens_are_unguessable_hex_strings(self):
        s = SessionStore(clock=Clock())
        toks = {s.login("u") for _ in range(50)}
        self.assertEqual(len(toks), 50)
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{32}", t) for t in toks))


class G_rotation(Base):
    def test_renew_rotates_invalidates_the_old_token_at_once_and_extends_the_expiry(self):
        s = self.mk()
        t1 = s.login("alice")
        self.c.t += 10
        t2 = s.renew(t1)
        self.assertEqual((t2, self.f.n), ("tk2", 2))
        self.assertIsNone(s.validate(t1))  # not even for an instant, not even inside the grace window
        self.assertEqual(s.validate(t2), "alice")
        self.c.t = 1069
        self.assertEqual(s.validate(t2), "alice")
        self.c.t = 1070  # renewed at 1010, ttl 60
        self.assertIsNone(s.validate(t2))

    def test_only_the_most_recent_previous_token_is_remembered(self):
        s = self.mk()
        t1 = s.login("alice")
        t2 = s.renew(t1)
        t3 = s.renew(t2)
        self.assertEqual((t2, t3), ("tk2", "tk3"))
        self.assertIsNone(s.renew(t1))  # two generations old: unknown, and it does not hurt the session
        self.assertEqual(s.validate(t3), "alice")
        self.assertEqual(self.f.n, 3)
        self.assertEqual(s.renew(t2), t3)  # the previous one is still honoured inside the grace window

    def test_the_expiry_is_capped_by_max_age_after_rotation(self):
        s = self.mk(max_age=100)
        a = s.login("bob")
        self.c.t = 1050
        b = s.renew(a)  # expiry min(1110, 1100) = 1100
        self.c.t = 1099
        self.assertEqual(s.validate(b), "bob")
        self.c.t = 1100
        self.assertIsNone(s.validate(b))

    def test_rotation_chain_keeps_the_session_alive_until_max_age(self):
        s = self.mk(max_age=100)
        tok = s.login("u")
        for t in (1050, 1090):
            self.c.t = t
            tok = s.renew(tok)
            self.assertIsNotNone(tok, t)
        self.c.t = 1099
        self.assertEqual(s.validate(tok), "u")
        self.c.t = 1100
        self.assertIsNone(s.validate(tok))
        self.assertIsNone(s.renew(tok))


class G_grace_reuse(Base):
    def test_retry_inside_the_grace_window_returns_the_same_new_token_without_rotating(self):
        s = self.mk()
        t1 = s.login("alice")
        self.c.t = 1010
        t2 = s.renew(t1)
        self.c.t = 1014  # rotated_at + grace - 1
        self.assertEqual(s.renew(t1), t2)
        self.assertEqual(s.renew(t1), t2)
        self.assertEqual(self.f.n, 2)  # no new token was issued by the retries
        self.assertIsNone(s.validate(t1))
        self.c.t = 1069
        self.assertEqual(s.validate(t2), "alice")  # the retries did not extend the expiry (1070)
        self.c.t = 1070
        self.assertIsNone(s.validate(t2))

    def test_reuse_at_exactly_the_grace_limit_destroys_the_whole_session(self):
        s = self.mk()
        t1 = s.login("alice")
        self.c.t = 1010
        t2 = s.renew(t1)
        self.c.t = 1015  # rotated_at + grace: no longer a retry
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.validate(t2))  # the current token died with the session
        self.assertIsNone(s.renew(t2))
        self.assertIsNone(s.renew(t1))
        self.assertEqual(self.f.n, 2)

    def test_reuse_detection_only_destroys_that_session(self):
        s = self.mk()
        a1, b1 = s.login("alice"), s.login("alice")
        c1 = s.login("carol")
        a2 = s.renew(a1)
        self.c.t += 6
        self.assertIsNone(s.renew(a1))  # replay of a1 after the grace window
        self.assertIsNone(s.validate(a2))
        self.assertEqual(s.validate(b1), "alice")  # same user, other session: untouched
        self.assertEqual(s.validate(c1), "carol")

    def test_a_second_rotation_restarts_the_grace_clock_for_the_new_previous_token(self):
        s = self.mk()
        t1 = s.login("u")
        self.c.t = 1010
        t2 = s.renew(t1)
        self.c.t = 1020
        t3 = s.renew(t2)
        self.c.t = 1024
        self.assertEqual(s.renew(t2), t3)  # grace counted from the second rotation
        self.assertIsNone(s.renew(t1))
        self.assertEqual(s.validate(t3), "u")

    def test_grace_never_outlives_the_session(self):
        s = self.mk(ttl=3, grace=10)
        t1 = s.login("u")
        self.c.t = 1002
        t2 = s.renew(t1)  # expires at 1005
        self.c.t = 1004
        self.assertEqual(s.renew(t1), t2)  # alive and inside the grace window
        self.c.t = 1006
        self.assertIsNone(s.renew(t1))  # inside the grace window but the session expired
        self.assertIsNone(s.validate(t2))

    def test_grace_is_cut_off_by_max_age_too(self):
        s = self.mk(ttl=60, grace=100, max_age=50)
        t1 = s.login("u")
        self.c.t = 1010
        t2 = s.renew(t1)  # expires at min(1070, 1050) = 1050
        self.c.t = 1049
        self.assertEqual(s.renew(t1), t2)
        self.c.t = 1050
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.renew(t2))


class G_expiry_boundaries(Base):
    def test_exact_expiry_is_expired_for_validate_and_renew(self):
        s = self.mk()
        t = s.login("u")
        self.c.t = 1059
        self.assertEqual(s.validate(t), "u")
        self.c.t = 1060
        self.assertIsNone(s.validate(t))
        self.assertIsNone(s.renew(t))
        self.assertEqual(self.f.n, 1)
        self.c.t = 1000
        self.assertIsNone(s.validate(t))  # the failed renew destroyed it; nothing brings it back

    def test_renew_one_tick_before_expiry_works_and_starts_a_fresh_ttl(self):
        s = self.mk()
        t = s.login("u")
        self.c.t = 1059
        t2 = s.renew(t)
        self.assertEqual(t2, "tk2")
        self.c.t = 1118
        self.assertEqual(s.validate(t2), "u")
        self.c.t = 1119
        self.assertIsNone(s.validate(t2))

    def test_max_age_is_exclusive_even_when_ttl_is_longer(self):
        s = self.mk(ttl=500, max_age=100)
        t = s.login("u")
        self.c.t = 1099
        self.assertEqual(s.validate(t), "u")
        self.c.t = 1100
        self.assertIsNone(s.validate(t))
        self.assertIsNone(s.renew(t))

    def test_an_expired_session_cannot_be_renewed_by_its_previous_token_either(self):
        s = self.mk()
        t1 = s.login("u")
        self.c.t = 1030
        t2 = s.renew(t1)
        self.c.t = 1090  # expired at 1090; grace long over as well
        self.assertIsNone(s.renew(t1))
        self.assertIsNone(s.renew(t2))
        self.assertIsNone(s.validate(t2))


class G_untrusted_tokens(Base):
    def test_non_string_and_empty_tokens_never_raise_and_never_issue_tokens(self):
        s = self.mk()
        s.login("u")
        before = self.f.n
        for bad in (None, "", b"tk1", 5, 1.5, [], ["tk1"], ("tk1",), {"t": 1}, object(), True):
            self.assertIsNone(s.validate(bad), repr(bad))
            self.assertIsNone(s.renew(bad), repr(bad))
        self.assertEqual(self.f.n, before)
        self.assertEqual(s.validate("tk1"), "u")

    def test_tokens_are_compared_exactly(self):
        s = self.mk()
        t = s.login("u")
        for bad in ("TK1", "tk1 ", " tk1", "tk", "tk11", "tk1\n", "t k1", "tk1\x00", "Tk1"):
            self.assertIsNone(s.validate(bad), repr(bad))
            self.assertIsNone(s.renew(bad), repr(bad))
        self.assertEqual(s.validate(t), "u")
        self.assertEqual(self.f.n, 1)

    def test_a_token_acts_only_on_its_own_session(self):
        s = self.mk()
        a, b = s.login("alice"), s.login("bob")
        a2 = s.renew(a)
        self.c.t += 6
        s.renew(a)  # reuse: destroys alice's session only
        self.assertIsNone(s.validate(a2))
        self.assertEqual(s.validate(b), "bob")
        b2 = s.renew(b)
        self.assertEqual(s.validate(b2), "bob")

    def test_users_are_compared_exactly_and_bad_revoke_arguments_raise(self):
        s = self.mk()
        lower, upper = s.login("a"), s.login("A")
        spaced = s.login("a ")
        self.assertEqual(s.revoke_user("a"), 1)
        self.assertIsNone(s.validate(lower))
        self.assertEqual((s.validate(upper), s.validate(spaced)), ("A", "a "))
        for bad in ("", None, 5, b"a", ["a"]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                s.revoke_user(bad)

    def test_token_issuance_count_is_exact(self):
        s = self.mk()
        t1 = s.login("u")  # 1
        t2 = s.renew(t1)  # 2
        s.renew(t1)  # retry: no issuance
        s.renew("bogus")  # none
        s.renew(t2)  # 3
        self.assertEqual(self.f.n, 3)


class G_revoke_isolation(Base):
    def test_revoke_destroys_every_session_and_every_token_of_the_user(self):
        s = self.mk()
        a1 = s.login("alice")
        a1b = s.renew(a1)  # a1 is previous now
        a2 = s.login("alice")
        b1 = s.login("bob")
        self.assertEqual(s.revoke_user("alice"), 2)
        for t in (a1, a1b, a2):
            self.assertIsNone(s.validate(t))
            self.assertIsNone(s.renew(t))
        self.assertEqual(s.validate(b1), "bob")
        self.assertEqual(s.revoke_user("alice"), 0)
        self.assertEqual(s.revoke_user("nobody"), 0)

    def test_after_revoke_new_logins_work_and_old_tokens_stay_dead(self):
        s = self.mk()
        old = s.login("alice")
        s.revoke_user("alice")
        new = s.login("alice")
        self.assertNotEqual(old, new)
        self.assertEqual(s.validate(new), "alice")
        self.assertIsNone(s.validate(old))
        self.c.t += 1
        self.assertIsNone(s.renew(old))
        self.assertEqual(s.validate(new), "alice")


class G_concurrency_v4(Base):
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

    def test_simultaneous_renewals_of_one_token_rotate_exactly_once(self):
        s = self.mk()
        t1 = s.login("u")
        out = self.run_threads(lambda i: s.renew(t1), 24)
        self.assertEqual(set(out), {"tk2"})
        self.assertEqual(self.f.n, 2)
        self.assertEqual(s.validate("tk2"), "u")
        self.assertIsNone(s.validate(t1))

    def test_replays_after_the_grace_window_all_fail_and_the_session_dies(self):
        s = self.mk()
        t1 = s.login("u")
        t2 = s.renew(t1)
        self.c.t += 5
        out = self.run_threads(lambda i: s.renew(t1), 16)
        self.assertEqual(out, [None] * 16)
        self.assertIsNone(s.validate(t2))
        self.assertEqual(self.f.n, 2)

    def test_many_sessions_renewing_in_parallel_never_cross(self):
        s = self.mk()
        toks = {f"u{i}": s.login(f"u{i}") for i in range(20)}
        out = self.run_threads(lambda i: (f"u{i}", s.renew(toks[f"u{i}"])), 20)
        self.assertEqual(len({t for _, t in out}), 20)
        for u, t in out:
            self.assertEqual(s.validate(t), u)
            self.assertIsNone(s.validate(toks[u]))


if __name__ == "__main__":
    unittest.main()
