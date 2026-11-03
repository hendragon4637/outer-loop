"""In-memory data export requests. Stdlib only. See requirements-and-assumptions.md."""
import copy
import threading
import time


class Exports:
    def __init__(self, clock=time.monotonic, notify=None, ttl=60):
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not ttl > 0:
            raise ValueError("ttl must be a number > 0")  # `not ttl > 0` also rejects NaN
        if notify is not None and not callable(notify):
            raise ValueError("notify must be None or callable")
        self._clock, self._notify, self._ttl = clock, notify, ttl
        # One RLock held across mutation AND notify: a failed notify is rolled back before
        # any other thread can observe the change. shortcut: a slow notify blocks all
        # callers, and a notify that waits on another thread calling Exports deadlocks;
        # upgrade to per-key locks / post-commit dispatch if that matters.
        self._lock = threading.RLock()
        # key -> {"dataset", "rows" (None while requested), "expires", "downloaded"}
        self._items = {}

    def _live(self, key):
        """Entry for key if it exists and is not expired; drops expired entries. Lock held."""
        if not isinstance(key, str):
            return None
        e = self._items.get(key)
        if e is not None and e["rows"] is not None and self._clock() >= e["expires"]:
            del self._items[key]  # shortcut: lazy purge, entries never touched again stay in memory
            return None
        return e

    def _emit(self, kind, key):
        if self._notify is not None:
            self._notify({"kind": kind, "key": key})

    def request(self, key, dataset):
        for v in (key, dataset):
            if not isinstance(v, str) or not v:
                raise ValueError("key and dataset must be non-empty str")
        with self._lock:
            e = self._live(key)
            if e is not None:
                if e["dataset"] != dataset:
                    raise ValueError("key already exists with a different dataset")
                return True
            self._items[key] = {"dataset": dataset, "rows": None, "expires": None, "downloaded": False}
            try:
                self._emit("requested", key)
            except BaseException:
                del self._items[key]
                raise
            return True

    def complete(self, key, rows):
        if not isinstance(rows, list):
            raise ValueError("rows must be a list")
        with self._lock:
            e = self._live(key)
            if e is None:
                return False
            if e["rows"] is not None:
                if e["rows"] == rows:
                    return True  # validity not extended, no notify
                raise ValueError("export already completed with different rows")
            e["rows"] = copy.deepcopy(rows)  # deepcopy first: an uncopyable row leaves nothing behind
            e["expires"] = self._clock() + self._ttl
            try:
                self._emit("ready", key)
            except BaseException:
                e["rows"] = e["expires"] = None
                raise
            return True

    def fetch(self, key):
        with self._lock:
            e = self._live(key)
            if e is None or e["rows"] is None:
                return None
            out = copy.deepcopy(e["rows"])
            if not e["downloaded"]:
                e["downloaded"] = True
                try:
                    self._emit("downloaded", key)
                except BaseException:
                    e["downloaded"] = False
                    raise
            return out

    def state(self, key):
        with self._lock:
            e = self._live(key)
            return None if e is None else ("requested" if e["rows"] is None else "ready")
