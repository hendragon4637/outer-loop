"""In-memory seat holds. Stdlib only. Thread safe via one RLock."""
import numbers
import threading
import time
from collections import namedtuple

_Hold = namedtuple("_Hold", "event qty expires confirmed")


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_str(v):
    return isinstance(v, str) and v != ""


class TicketDesk:
    def __init__(self, clock=time.monotonic, notify=None):
        if notify is not None and not callable(notify):
            raise TypeError("notify must be None or callable")
        self._clock = clock
        self._notify = notify
        self._lock = threading.RLock()  # re-entrant: notify may call free()
        self._seats = {}
        self._holds = {}  # hold_id -> _Hold; expired entries are purged

    # An entry is active iff now < expires (end exclusive). Purging on every
    # call makes expiry permanent even if a test clock runs backwards.
    # shortcut: O(holds) per call, switch to a heap of expiries if holds get large.
    def _purge(self, now):
        dead = [k for k, h in self._holds.items() if not h.confirmed and h.expires <= now]
        for k in dead:
            del self._holds[k]

    def _free(self, event):
        used = sum(h.qty for h in self._holds.values() if h.event == event)
        return self._seats.get(event, 0) - used

    def _emit(self, snap, kind, hold_id, h):
        """Call notify after the change; on any exception restore snapshot and re-raise."""
        if self._notify is None:
            return
        try:
            self._notify({"kind": kind, "hold_id": hold_id, "event": h.event, "qty": h.qty})
        except BaseException:
            self._seats, self._holds = snap
            raise

    def _snap(self):
        return (dict(self._seats), dict(self._holds)) if self._notify else None

    def add_seats(self, event, qty):
        if not _is_str(event) or not _is_int(qty) or qty <= 0:
            raise ValueError("bad event or qty")
        with self._lock:
            self._seats[event] = self._seats.get(event, 0) + qty

    def free(self, event):
        with self._lock:
            self._purge(self._clock())
            return self._free(event) if isinstance(event, str) else 0

    def hold(self, hold_id, event, qty, ttl):
        if not (_is_str(hold_id) and _is_str(event) and _is_int(qty) and qty > 0
                and isinstance(ttl, numbers.Real) and not isinstance(ttl, bool)
                and ttl == ttl and ttl > 0):
            raise ValueError("bad hold arguments")
        with self._lock:
            now = self._clock()
            self._purge(now)
            cur = self._holds.get(hold_id)
            if cur is not None:
                if (cur.event, cur.qty) == (event, qty):
                    return True  # repeat: no extra seats, no ttl extension, no notify
                raise ValueError("hold_id already in use with different event or qty")
            if self._free(event) < qty:
                return False
            expires = now + ttl
            if not expires > now:
                raise ValueError("ttl too small to represent")
            snap = self._snap()
            h = _Hold(event, qty, expires, False)
            self._holds[hold_id] = h
            self._emit(snap, "held", hold_id, h)
            return True

    def confirm(self, hold_id):
        if not isinstance(hold_id, str):
            return False
        with self._lock:
            self._purge(self._clock())
            h = self._holds.get(hold_id)
            if h is None:
                return False
            if h.confirmed:
                return True  # no notify: nothing changed
            snap = self._snap()
            h = h._replace(confirmed=True)
            self._holds[hold_id] = h
            self._emit(snap, "confirmed", hold_id, h)
            return True

    def cancel(self, hold_id):
        if not isinstance(hold_id, str):
            return False
        with self._lock:
            self._purge(self._clock())
            h = self._holds.get(hold_id)
            if h is None or h.confirmed:
                return False
            snap = self._snap()
            del self._holds[hold_id]
            self._emit(snap, "cancelled", hold_id, h)
            return True
