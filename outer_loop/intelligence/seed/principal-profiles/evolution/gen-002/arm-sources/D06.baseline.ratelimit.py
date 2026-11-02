"""Per-identity token-bucket rate limiter (stdlib only).

Identity comes from `peer`, or from X-Forwarded-For only when `peer` is a
configured trusted proxy. An optional penalty box blocks an identity after
consecutive denials. Behaviour is a pure function of the arguments and the
injected clock; nothing here reads or writes configuration.
"""
import math
import threading
import time
from collections.abc import Mapping

_MIN_PRUNE_AT = 1024


def _real(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _finite(x):
    try:
        return math.isfinite(x)
    except OverflowError:  # int too large for float
        return False


class _Bucket:
    __slots__ = ("tokens", "last", "strikes", "penalty_until")

    def __init__(self, tokens, last):
        self.tokens = tokens
        self.last = last  # highest clock reading seen; never moves backwards
        self.strikes = 0
        self.penalty_until = -math.inf


class RateLimiter:
    def __init__(self, rate, burst, clock=time.monotonic, trusted_proxies=(),
                 strikes=0, penalty_seconds=0):
        for name, v in (("rate", rate), ("burst", burst)):
            if not _real(v) or not _finite(v) or v <= 0:
                raise ValueError(f"{name} must be a finite real number > 0")
        if not isinstance(strikes, int) or isinstance(strikes, bool) or strikes < 0:
            raise ValueError("strikes must be an int >= 0")
        if not _real(penalty_seconds) or not _finite(penalty_seconds) or penalty_seconds < 0:
            raise ValueError("penalty_seconds must be a finite real number >= 0")
        if trusted_proxies is None:
            trusted_proxies = ()
        elif isinstance(trusted_proxies, str):
            trusted_proxies = (trusted_proxies,)  # a bare str would be split into characters
        self._rate = rate
        self._burst = burst
        self._clock = clock
        self._trusted = frozenset(trusted_proxies)
        self._strikes = strikes
        self._penalty = penalty_seconds
        self._state = {}
        self._lock = threading.Lock()
        self._prune_at = _MIN_PRUNE_AT

    def _identity(self, peer, headers):
        if peer not in self._trusted or not isinstance(headers, Mapping):
            return peer
        # Header names are case-insensitive. Repeated headers (differing case) are
        # joined in dict order, as HTTP does; any non-str value means "unusable".
        vals = [v for k, v in headers.items()
                if isinstance(k, str) and k.lower() == "x-forwarded-for"]
        if not vals or not all(isinstance(v, str) for v in vals):
            return peer
        for entry in reversed(",".join(vals).split(",")):
            entry = entry.strip()
            if entry and entry not in self._trusted:
                return entry
        return peer

    def allow(self, peer, headers=None, cost=1):
        if not isinstance(peer, str) or not peer:
            raise ValueError("peer must be a non-empty str")
        if not _real(cost) or not cost > 0 or cost == math.inf:  # `not cost > 0` also catches NaN
            raise ValueError("cost must be a finite real number > 0")
        ident = self._identity(peer, headers)
        with self._lock:
            now = self._clock()
            if len(self._state) >= self._prune_at:
                self._prune(now)
            b = self._state.get(ident)
            if b is None:
                b = self._state[ident] = _Bucket(float(self._burst), now)
            elif now > b.last:
                b.tokens = min(self._burst, b.tokens + (now - b.last) * self._rate)
                b.last = now
            if now < b.penalty_until:
                return False, b.penalty_until - now
            if cost > self._burst:
                retry = math.inf
            elif b.tokens >= cost:
                b.tokens -= cost
                b.strikes = 0
                return True, 0.0
            else:
                retry = (cost - b.tokens) / self._rate
            if self._strikes:
                b.strikes += 1
                if b.strikes >= self._strikes:
                    b.strikes = 0
                    b.penalty_until = now + self._penalty
            return False, retry

    def _prune(self, now):
        """Drop identities indistinguishable from a brand-new one (full bucket,
        no strikes, no pending penalty) so the table cannot grow without bound
        from idle identities. Identities that are throttled or penalised stay.
        shortcut: a flood of distinct *active* identities is not bounded; upgrade
        to an LRU cap if that threat matters."""
        rate, burst = self._rate, self._burst
        for k, b in list(self._state.items()):
            if (b.strikes == 0 and b.penalty_until <= max(b.last, now)
                    and b.tokens + max(0.0, now - b.last) * rate >= burst):
                del self._state[k]
        self._prune_at = max(_MIN_PRUNE_AT, 2 * len(self._state))
