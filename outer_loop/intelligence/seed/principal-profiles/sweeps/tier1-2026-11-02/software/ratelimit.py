"""Token-bucket rate limiter. Spec: spec-token-bucket-rate-limiter/SPEC.md (CAP-1..CAP-5)."""
import threading
import time


class TokenBucketLimiter:
    def __init__(self, rate, capacity, clock=time.monotonic):
        if rate <= 0 or capacity <= 0:
            raise ValueError("rate and capacity must be > 0")
        self._rate, self._capacity, self._clock = float(rate), float(capacity), clock
        self._buckets = {}  # key -> [tokens, last_seen]; shortcut: never evicts idle keys (non-goal)
        self._lock = threading.Lock()

    def _refill(self, key):
        now = self._clock()
        b = self._buckets.get(key)
        if b is None:
            b = self._buckets[key] = [self._capacity, now]
        elif now > b[1]:  # a clock moving backwards mints nothing and is not remembered
            b[0] = min(self._capacity, b[0] + (now - b[1]) * self._rate)
            b[1] = now
        return b

    @staticmethod
    def _check_cost(cost):
        if cost <= 0:
            raise ValueError("cost must be > 0")

    def allow(self, key, cost=1):
        self._check_cost(cost)
        with self._lock:
            b = self._refill(key)
            if b[0] < cost:  # tokens never exceed capacity, so this also denies cost > capacity
                return False
            b[0] -= cost
            return True

    def retry_after(self, key, cost=1):
        self._check_cost(cost)
        if cost > self._capacity:
            return None
        with self._lock:
            missing = cost - self._refill(key)[0]
        return 0 if missing <= 0 else missing / self._rate
