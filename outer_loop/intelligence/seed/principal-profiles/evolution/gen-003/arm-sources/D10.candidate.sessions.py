"""In-memory session store with token rotation. Stdlib only.

One lock guards all state; every public method holds it for its whole body.
"""
import secrets
import threading
import time


class _Session:
    __slots__ = ("user", "born", "expires", "cur", "prev", "rot")

    def __init__(self, user, born, expires, cur):
        self.user, self.born, self.expires, self.cur = user, born, expires, cur
        self.prev = None
        self.rot = None


def _is_str(x):
    # Exact type: a str subclass could override __eq__/__hash__ and lie to a dict lookup.
    return type(x) is str and x != ""


class SessionStore:
    def __init__(self, clock=time.monotonic, ttl=60, grace=5, max_age=3600, new_token=None):
        self._clock = clock
        self._ttl, self._grace, self._max_age = ttl, grace, max_age
        self._new = new_token if new_token is not None else (lambda: secrets.token_hex(16))
        self._lock = threading.Lock()
        self._tok = {}    # token (current or previous) -> _Session
        self._users = {}  # user -> set of _Session
        # shortcut: expired sessions are only removed on renew/revoke_user, never swept; add a sweep if memory matters.

    # -- internals (call with lock held) --
    def _alive(self, s, now):
        return now < s.expires and now < s.born + self._max_age

    def _issue(self):
        tok = self._new()
        if not _is_str(tok) or tok in self._tok:
            raise RuntimeError("new_token must return a fresh non-empty str")
        return tok

    def _destroy(self, s):
        for t in (s.cur, s.prev):
            if t is not None and self._tok.get(t) is s:
                del self._tok[t]
        group = self._users.get(s.user)
        if group is not None:
            group.discard(s)
            if not group:
                del self._users[s.user]

    def _find(self, token):
        return self._tok.get(token) if _is_str(token) else None

    # -- public API --
    def login(self, user):
        if not _is_str(user):
            raise ValueError("user must be a non-empty str")
        with self._lock:
            now = self._clock()
            tok = self._issue()
            s = _Session(user, now, now + self._ttl, tok)
            self._tok[tok] = s
            self._users.setdefault(user, set()).add(s)
            return tok

    def validate(self, token):
        with self._lock:
            s = self._find(token)
            if s is None or s.cur != token or not self._alive(s, self._clock()):
                return None
            return s.user

    def renew(self, token):
        with self._lock:
            s = self._find(token)
            if s is None:
                return None
            now = self._clock()
            if not self._alive(s, now):
                self._destroy(s)
                return None
            if s.cur != token:
                if now < s.rot + self._grace:
                    return s.cur  # retry of a lost response: no rotation, no new_token, no expiry change
                self._destroy(s)  # previous token reused after grace: assume theft
                return None
            new = self._issue()
            if s.prev is not None:
                del self._tok[s.prev]
            s.prev, s.rot, s.cur = token, now, new
            s.expires = min(now + self._ttl, s.born + self._max_age)
            self._tok[new] = s
            return new

    def revoke_user(self, user):
        if not _is_str(user):
            raise ValueError("user must be a non-empty str")
        with self._lock:
            now = self._clock()
            group = list(self._users.get(user, ()))
            live = sum(1 for s in group if self._alive(s, now))
            for s in group:
                self._destroy(s)
            return live
