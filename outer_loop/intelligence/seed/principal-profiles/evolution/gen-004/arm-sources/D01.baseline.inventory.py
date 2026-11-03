"""In-memory inventory with expiring, all-or-nothing reservations (stdlib only).

One RLock guards all state, and the clock is read under that lock, so a
thread cannot act on a stale time reading. Expired reservations are purged
lazily at the start of every operation.
"""
import math
import numbers
import threading
import time


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_sku(v):
    return isinstance(v, str) and v != ""


class Inventory:
    def __init__(self, clock=time.monotonic, audit=None):
        self._clock = clock
        self._audit = audit
        self._lock = threading.RLock()
        self._stock = {}      # sku -> physical units added
        self._used = {}       # sku -> committed units + units held by active reservations
        self._active = {}     # order_id -> (items, start, expires)
        self._committed = {}  # order_id -> items

    # -- helpers (call with lock held) ------------------------------------
    def _now(self):
        """Clock reading, or None if the clock returned something unusable."""
        t = self._clock()
        if isinstance(t, bool) or not isinstance(t, numbers.Real) or t != t:
            return None
        return t

    def _drop(self, oid):
        items = self._active.pop(oid)[0]
        for sku, q in items.items():
            self._used[sku] -= q

    def _purge(self, now):
        # Fail closed: a bad clock expires nothing (stock stays held), see _now.
        # shortcut: O(active reservations) scan per call, use a heap if that grows large.
        if now is None:
            return
        for oid in [o for o, (_, _, exp) in self._active.items() if not now < exp]:
            self._drop(oid)

    # -- public API ------------------------------------------------------
    def add_stock(self, sku, qty):
        if not _is_sku(sku) or not _is_int(qty) or qty <= 0:
            raise ValueError("sku must be a non-empty str and qty an int > 0")
        with self._lock:
            self._stock[sku] = self._stock.get(sku, 0) + qty

    def available(self, sku):
        if not isinstance(sku, str):
            return 0
        with self._lock:
            # Bad clock: purge is skipped, so every active hold still counts (never over-reports).
            self._purge(self._now())
            return self._stock.get(sku, 0) - self._used.get(sku, 0)

    def reserve(self, order_id, items, ttl):
        if not _is_sku(order_id):
            raise ValueError("order_id must be a non-empty str")
        if not isinstance(items, dict) or not items:
            raise ValueError("items must be a non-empty dict")
        if not all(_is_sku(s) and _is_int(q) and q > 0 for s, q in items.items()):
            raise ValueError("items must map non-empty str sku to int qty > 0")
        if (isinstance(ttl, bool) or not isinstance(ttl, (int, float))
                or math.isnan(ttl) or ttl <= 0):
            raise ValueError("ttl must be a number > 0")
        items = dict(items)  # snapshot: later caller mutation must not alter the hold
        with self._lock:
            now = self._now()
            if now is None:
                raise RuntimeError("clock returned an unusable value; nothing changed")
            self._purge(now)
            prior = self._committed.get(order_id)
            if prior is None and order_id in self._active:
                prior = self._active[order_id][0]
            if prior is not None:
                if prior == items:
                    return True  # idempotent retry: nothing extra held, ttl not extended, audit not re-called
                raise ValueError("order_id already reserved with different items")
            for sku, q in items.items():
                if self._stock.get(sku, 0) - self._used.get(sku, 0) < q:
                    return False
            rec = (items, now, now + ttl)
            self._active[order_id] = rec
            for sku, q in items.items():
                self._used[sku] = self._used.get(sku, 0) + q
            try:
                if self._audit is not None:
                    for sku, q in items.items():
                        self._audit({"order_id": order_id, "sku": sku, "qty": q})
            except BaseException:
                if self._active.get(order_id) is rec:  # audit may have re-entered and released it
                    self._drop(order_id)
                raise
            # Fail closed if a re-entrant audit released the hold.
            return self._active.get(order_id) is rec

    def commit(self, order_id):
        if not isinstance(order_id, str):
            return False
        with self._lock:
            now = self._now()
            self._purge(now)
            if order_id in self._committed:
                return True
            rec = self._active.get(order_id)
            # Before `start` (clock went backwards): not yet active, so refuse.
            if rec is None or now is None or not rec[1] <= now:
                return False
            del self._active[order_id]
            self._committed[order_id] = rec[0]  # units stay in _used forever
            return True

    def release(self, order_id):
        if not isinstance(order_id, str):
            return False
        with self._lock:
            now = self._now()
            self._purge(now)
            rec = self._active.get(order_id)
            if rec is None or now is None or not rec[1] <= now:
                return False
            self._drop(order_id)
            return True
