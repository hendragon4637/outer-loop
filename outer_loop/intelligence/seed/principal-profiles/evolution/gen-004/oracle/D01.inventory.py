import threading
import time


def _pos_int(v):
    return type(v) is int and v > 0


class Inventory:
    def __init__(self, clock=time.monotonic, audit=None):
        self.clock, self.audit = clock, audit
        self.stock, self.res, self.lock = {}, {}, threading.RLock()

    def _live(self, r, now):
        return r["state"] == "committed" or (r["state"] == "reserved" and now < r["exp"])

    def _held(self, sku, now):
        return sum(r["items"].get(sku, 0) for r in self.res.values() if self._live(r, now))

    def add_stock(self, sku, qty):
        if not (isinstance(sku, str) and sku) or not _pos_int(qty):
            raise ValueError("add_stock")
        with self.lock:
            self.stock[sku] = self.stock.get(sku, 0) + qty

    def available(self, sku):
        with self.lock:
            return self.stock.get(sku, 0) - self._held(sku, self.clock())

    def reserve(self, order_id, items, ttl):
        if not (isinstance(order_id, str) and order_id):
            raise ValueError("order_id")
        if type(items) is not dict or not items or not all(isinstance(k, str) and k and _pos_int(v) for k, v in items.items()):
            raise ValueError("items")
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not ttl > 0 or ttl != ttl:
            raise ValueError("ttl")
        with self.lock:
            now = self.clock()
            r = self.res.get(order_id)
            if r is not None and self._live(r, now):
                if r["items"] == items:
                    return True
                raise ValueError("order_id reused with different items")
            for k, v in items.items():
                if self.stock.get(k, 0) - self._held(k, now) < v:
                    return False
            new = {"items": dict(items), "exp": now + ttl, "state": "reserved"}
            old = self.res.get(order_id)
            self.res[order_id] = new
            try:
                if self.audit is not None:
                    for k in items:
                        self.audit({"order_id": order_id, "sku": k, "qty": items[k]})
            except BaseException:
                if old is None:
                    del self.res[order_id]
                else:
                    self.res[order_id] = old
                raise
            return True

    def commit(self, order_id):
        with self.lock:
            r = self.res.get(order_id) if isinstance(order_id, str) else None
            if r is None:
                return False
            if r["state"] == "committed":
                return True
            if r["state"] != "reserved" or not self.clock() < r["exp"]:
                return False
            r["state"] = "committed"
            return True

    def release(self, order_id):
        with self.lock:
            r = self.res.get(order_id) if isinstance(order_id, str) else None
            if r is None or r["state"] != "reserved" or not self.clock() < r["exp"]:
                return False
            r["state"] = "released"
            return True
