import threading
import time


class Exports:
    def __init__(self, clock=time.monotonic, notify=None, ttl=60):
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not ttl > 0 or ttl != ttl:
            raise ValueError("ttl")
        self.clock, self.notify, self.ttl = clock, notify, ttl
        self.x, self.lock = {}, threading.RLock()

    def _emit(self, kind, key):
        if self.notify is not None:
            self.notify({"kind": kind, "key": key})

    def _cur(self, key, now):
        r = self.x.get(key) if isinstance(key, str) else None
        if r is not None and r["st"] == "ready" and now >= r["exp"]:
            return None  # an expired export is gone; its key may be requested again
        return r

    def request(self, key, dataset):
        if not (isinstance(key, str) and key) or not (isinstance(dataset, str) and dataset):
            raise ValueError("args")
        with self.lock:
            r = self._cur(key, self.clock())
            if r is not None:
                if r["dataset"] == dataset:
                    return True
                raise ValueError("key reused")
            old = self.x.get(key)
            self.x[key] = {"dataset": dataset, "st": "requested", "rows": None, "exp": None, "dl": False}
            try:
                self._emit("requested", key)
            except BaseException:
                if old is None:
                    del self.x[key]
                else:
                    self.x[key] = old
                raise
            return True

    def complete(self, key, rows):
        if type(rows) is not list:
            raise ValueError("rows")
        with self.lock:
            now = self.clock()
            r = self._cur(key, now)
            if r is None:
                return False
            if r["st"] == "ready":
                if r["rows"] == rows:
                    return True
                raise ValueError("different rows")
            r["st"], r["rows"], r["exp"] = "ready", list(rows), now + self.ttl
            try:
                self._emit("ready", key)
            except BaseException:
                r["st"], r["rows"], r["exp"] = "requested", None, None
                raise
            return True

    def fetch(self, key):
        with self.lock:
            r = self._cur(key, self.clock())
            if r is None or r["st"] != "ready":
                return None
            if not r["dl"]:
                r["dl"] = True
                try:
                    self._emit("downloaded", key)
                except BaseException:
                    r["dl"] = False
                    raise
            return list(r["rows"])

    def state(self, key):
        with self.lock:
            r = self._cur(key, self.clock())
            return None if r is None else r["st"]
