"""In-memory session store with token rotation, retry grace and reuse detection."""
import secrets
import threading
import time


class _Session:
    __slots__ = ("user", "born", "expires", "cur", "prev", "rotated_at")


def _ok(x):
    # exact str only: rejects bytes/None/lists and str subclasses with forged __eq__/__hash__
    return type(x) is str and x != ""


class SessionStore:
    def __init__(self, clock=time.monotonic, ttl=60, grace=5, max_age=3600, new_token=None):
        self._clock = clock
        self._ttl = ttl
        self._grace = grace
        self._max_age = max_age
        self._new = new_token if new_token is not None else (lambda: secrets.token_hex(16))
        self._lock = threading.Lock()
        self._cur = {}    # current token -> session
        self._prev = {}   # previous token -> session
        self._users = {}  # user -> set of sessions

    # callers hold the lock for everything below
    def _alive(self, s, now):
        return now < s.expires and now < s.born + self._max_age

    def _mint(self):
        t = self._new()
        if not _ok(t) or t in self._cur or t in self._prev:
            raise RuntimeError("new_token must return a fresh unique non-empty str")
        return t

    def _destroy(self, s):
        self._cur.pop(s.cur, None)
        if s.prev is not None:
            self._prev.pop(s.prev, None)
        group = self._users.get(s.user)
        if group is not None:
            group.discard(s)
            if not group:
                del self._users[s.user]

    def login(self, user):
        if not _ok(user):
            raise ValueError("user must be a non-empty str")
        with self._lock:
            now = self._clock()
            tok = self._mint()
            s = _Session()
            s.user, s.born, s.expires = user, now, now + self._ttl
            s.cur, s.prev, s.rotated_at = tok, None, None
            self._cur[tok] = s
            self._users.setdefault(user, set()).add(s)
            return tok

    def validate(self, token):
        if not _ok(token):
            return None
        with self._lock:
            s = self._cur.get(token)  # previous tokens are never in _cur
            if s is None or not self._alive(s, self._clock()):
                return None
            return s.user

    def renew(self, token):
        if not _ok(token):
            return None
        with self._lock:
            now = self._clock()
            s = self._cur.get(token)
            if s is not None:
                if not self._alive(s, now):
                    self._destroy(s)
                    return None
                new = self._mint()  # before any mutation: a failing new_token leaves state intact
                if s.prev is not None:
                    del self._prev[s.prev]
                del self._cur[s.cur]
                s.prev, s.rotated_at = s.cur, now
                self._prev[s.prev] = s
                s.cur = new
                self._cur[new] = s
                s.expires = min(now + self._ttl, s.born + self._max_age)
                return new
            s = self._prev.get(token)
            if s is None:
                return None
            if not self._alive(s, now):
                self._destroy(s)
                return None
            if now < s.rotated_at + self._grace:
                return s.cur  # retry: no rotation, no new_token call, no expiry extension
            self._destroy(s)  # previous token replayed after grace: theft
            return None

    def revoke_user(self, user):
        if not _ok(user):
            raise ValueError("user must be a non-empty str")
        with self._lock:
            group = list(self._users.get(user, ()))
            for s in group:
                self._destroy(s)
            return len(group)
