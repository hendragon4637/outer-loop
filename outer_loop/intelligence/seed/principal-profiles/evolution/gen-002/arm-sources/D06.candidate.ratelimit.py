"""Token-bucket rate limiter, stdlib only (R1-R5, E1 identity, E2 penalty box)."""
import math
import threading
import time


class RateLimiter:
    def __init__(self, rate, burst, clock=time.monotonic, trusted_proxies=(), strikes=0, penalty_seconds=0):
        # `not (x > 0)` also rejects NaN
        if not (rate > 0) or not (burst > 0) or not (strikes >= 0) or not (penalty_seconds >= 0):
            raise ValueError("rate, burst must be > 0; strikes, penalty_seconds must be >= 0")
        self.rate, self.burst, self.clock = rate, burst, clock
        self.strikes, self.penalty_seconds = strikes, penalty_seconds
        self.trusted = frozenset(trusted_proxies)
        self._state = {}  # shortcut: never evicted; add TTL eviction if identities are unbounded
        self._lock = threading.Lock()  # shortcut: one global lock; stripe it if contention shows up

    def _identity(self, peer, headers):
        """Client identity: X-Forwarded-For is honoured only when `peer` is a trusted proxy."""
        if peer not in self.trusted or not isinstance(headers, dict):
            return peer
        vals = [v for k, v in headers.items() if isinstance(k, str) and k.lower() == "x-forwarded-for"]
        if not vals or not all(isinstance(v, str) for v in vals):
            return peer
        for entry in reversed(",".join(vals).split(",")):
            entry = entry.strip()
            if entry and entry not in self.trusted:
                return entry
        return peer

    def allow(self, peer, headers=None, cost=1):
        if not isinstance(peer, str) or not peer:
            raise ValueError("peer must be a non-empty str")
        if (isinstance(cost, bool) or not isinstance(cost, (int, float))
                or math.isnan(cost) or math.isinf(cost) or cost <= 0):
            raise ValueError("cost must be a finite real number > 0")
        ident = self._identity(peer, headers)
        with self._lock:
            now = self.clock()
            st = self._state.get(ident)
            if st is None:
                st = self._state[ident] = [float(self.burst), now, 0, None]  # tokens, last, strikes, penalty_until
            tokens, last, strikes, until = st
            if now > last:
                tokens = min(self.burst, tokens + (now - last) * self.rate)
                last = now
            st[0], st[1] = tokens, last
            if until is not None and now < until:
                return False, until - now  # penalty: no cost, no strike
            if cost <= self.burst and tokens >= cost:
                st[0], st[2] = tokens - cost, 0
                return True, 0.0
            retry = math.inf if cost > self.burst else (cost - tokens) / self.rate
            if self.strikes:
                st[2] = strikes + 1
                if st[2] >= self.strikes:
                    st[2], st[3] = 0, now + self.penalty_seconds
            return False, retry
