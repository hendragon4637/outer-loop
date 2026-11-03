"""In-memory inventory with all-or-nothing, expiring reservations (stdlib only)."""
import math
import numbers
import threading
import time


def _ok_str(x):
    return isinstance(x, str) and x != ""


def _ok_qty(q):
    return isinstance(q, int) and not isinstance(q, bool) and q > 0


class Inventory:
    def __init__(self, clock=time.monotonic, audit=None):
        self._clock = clock
        self._audit = audit
        self._lock = threading.RLock()  # re-entrant: audit may call back in
        self._stock = {}         # sku -> physical units
        self._cq = {}            # sku -> committed units
        self._reservations = {}  # order_id -> (items, expiry)
        self._committed = {}     # order_id -> items

    # shortcut: every op is O(active reservations) and runs under one global lock;
    # upgrade to per-sku counters/locks if profiling shows contention.
    def _purge(self, now):
        for o in [o for o, (_, exp) in self._reservations.items() if now >= exp]:
            del self._reservations[o]

    def _held(self, now):
        held = {}
        for items, exp in self._reservations.values():
            if now < exp:  # expiry is exclusive
                for s, q in items.items():
                    held[s] = held.get(s, 0) + q
        return held

    def add_stock(self, sku, qty):
        if not _ok_str(sku) or not _ok_qty(qty):
            raise ValueError("bad sku/qty")
        with self._lock:
            self._stock[sku] = self._stock.get(sku, 0) + qty

    def available(self, sku):
        if not isinstance(sku, str):
            return 0
        with self._lock:
            now = self._clock()
            return (self._stock.get(sku, 0) - self._cq.get(sku, 0)
                    - self._held(now).get(sku, 0))

    def reserve(self, order_id, items, ttl):
        if not _ok_str(order_id):
            raise ValueError("bad order_id")
        if not isinstance(items, dict) or not items:
            raise ValueError("bad items")
        for s, q in items.items():
            if not _ok_str(s) or not _ok_qty(q):
                raise ValueError("bad line")
        # Assumption: non-finite ttl (inf) is rejected so no claim can live forever.
        if (not isinstance(ttl, numbers.Real) or isinstance(ttl, bool)
                or ttl != ttl or not ttl > 0 or ttl in (math.inf,)):
            raise ValueError("bad ttl")
        items = dict(items)  # private copy, caller order kept for audit
        with self._lock:
            now = self._clock()
            try:
                exp = now + ttl
            except OverflowError:
                raise ValueError("bad ttl") from None
            if exp != exp or exp == math.inf:
                raise ValueError("bad ttl")
            self._purge(now)
            prior = self._committed.get(order_id)
            if prior is None and order_id in self._reservations:
                prior = self._reservations[order_id][0]
            if prior is not None:
                if prior != items:
                    raise ValueError("order_id reused with different items")
                self._call_audit(order_id, items)  # already held; nothing to roll back
                return True
            held = self._held(now)
            for s, q in items.items():
                if q > self._stock.get(s, 0) - self._cq.get(s, 0) - held.get(s, 0):
                    return False
            self._reservations[order_id] = (items, exp)
            try:
                self._call_audit(order_id, items)
            except BaseException:
                self._reservations.pop(order_id, None)
                raise
            return True

    def _call_audit(self, order_id, items):
        if self._audit is not None:
            for s, q in items.items():
                self._audit({"order_id": order_id, "sku": s, "qty": q})

    def commit(self, order_id):
        if not isinstance(order_id, str):
            return False
        with self._lock:
            now = self._clock()
            self._purge(now)
            if order_id in self._committed:
                return True
            r = self._reservations.get(order_id)
            if r is None:
                return False
            items = r[0]
            new = {s: self._cq.get(s, 0) + q for s, q in items.items()}
            try:
                self._committed[order_id] = items
                del self._reservations[order_id]
                self._cq.update(new)  # last step: nothing to undo after it
            except BaseException:
                self._reservations[order_id] = r
                self._committed.pop(order_id, None)
                raise
            return True

    def release(self, order_id):
        if not isinstance(order_id, str):
            return False
        with self._lock:
            self._purge(self._clock())
            return self._reservations.pop(order_id, None) is not None
