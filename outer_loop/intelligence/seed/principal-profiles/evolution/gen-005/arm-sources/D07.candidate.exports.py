"""In-memory data export requests: request -> complete (worker) -> fetch while valid."""
import copy
import numbers
import threading
import time


class Exports:
    def __init__(self, clock=time.monotonic, notify=None, ttl=60):
        if (isinstance(ttl, bool) or not isinstance(ttl, numbers.Real)
                or ttl != ttl or ttl <= 0):
            raise ValueError("ttl must be a number greater than 0")
        self._clock = clock
        self._notify = notify
        self._ttl = ttl
        # One re-entrant lock: notify runs under it, so a rolled-back change is never visible.
        self._lock = threading.RLock()
        self._d = {}  # key -> {"dataset", "state", "rows", "exp", "downloaded"}

    def _live(self, key, now):
        """Record for key, or None if unknown or expired (expired is dropped). Lock held."""
        if not isinstance(key, str):
            return None
        r = self._d.get(key)
        if r is not None and r["state"] == "ready" and now >= r["exp"]:
            del self._d[key]  # exp is exclusive: valid only for now < t + ttl
            return None
        return r

    def _emit(self, kind, key, undo):
        if self._notify is None:
            return
        try:
            self._notify({"kind": kind, "key": key})
        except BaseException:
            undo()
            raise

    def request(self, key, dataset):
        for v in (key, dataset):
            if not isinstance(v, str) or not v:
                raise ValueError("key and dataset must be non-empty str")
        with self._lock:
            r = self._live(key, self._clock())
            if r is not None:
                if r["dataset"] != dataset:
                    raise ValueError("key already requested for another dataset")
                return True  # retry: no change, no notify
            self._d[key] = {"dataset": dataset, "state": "requested", "rows": None,
                            "exp": None, "downloaded": False}
            self._emit("requested", key, lambda: self._d.pop(key, None))
            return True

    def complete(self, key, rows):
        if not isinstance(rows, list):
            raise ValueError("rows must be a list")
        stored = copy.deepcopy(rows)
        with self._lock:
            now = self._clock()
            r = self._live(key, now)
            if r is None:
                return False
            if r["state"] == "ready":
                if r["rows"] == stored:
                    return True  # retry: no change, validity not extended, no notify
                raise ValueError("export already completed with different rows")
            r.update(state="ready", rows=stored, exp=now + self._ttl, downloaded=False)

            def undo():
                r.update(state="requested", rows=None, exp=None, downloaded=False)
            self._emit("ready", key, undo)
            return True

    def fetch(self, key):
        with self._lock:
            r = self._live(key, self._clock())
            if r is None or r["state"] != "ready":
                return None
            out = copy.deepcopy(r["rows"])
            if not r["downloaded"]:
                r["downloaded"] = True
                self._emit("downloaded", key, lambda: r.update(downloaded=False))
            return out

    def state(self, key):
        try:
            with self._lock:
                r = self._live(key, self._clock())
                return None if r is None else r["state"]
        except Exception:
            return None
