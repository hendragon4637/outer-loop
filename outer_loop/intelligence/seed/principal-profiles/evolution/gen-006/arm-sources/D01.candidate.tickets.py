"""In-memory seat holds. Stdlib only. See requirements-and-assumptions.md."""
import math
import numbers
import threading
import time


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _is_name(v):
    return isinstance(v, str) and v != ""


class TicketDesk:
    def __init__(self, clock=time.monotonic, notify=None):
        self._clock = clock
        self._notify = notify
        # One RLock guards everything, notify included: rolling back a failed
        # notify is only safe if no other thread saw or used the changed seats.
        # Reentrant so notify may call free() on this desk.
        self._lock = threading.RLock()
        self._seats = {}   # event -> physical seats added
        self._holds = {}   # hold_id -> [event, qty, expires, confirmed]

    # shortcut: O(holds) scan per call, fine for in-memory use; keep per-event counters if holds reach 1e5+
    def _taken(self, event, now):
        return sum(h[1] for h in self._holds.values()
                   if h[0] == event and (h[3] or now < h[2]))

    def _sweep(self, now):
        # Drop expired unconfirmed holds so memory does not grow; invisible to callers.
        for k in [k for k, h in self._holds.items() if not h[3] and now >= h[2]]:
            del self._holds[k]

    def _emit(self, kind, hold_id, event, qty):
        if self._notify is not None:
            self._notify({"kind": kind, "hold_id": hold_id, "event": event, "qty": qty})

    def add_seats(self, event, qty):
        if not _is_name(event) or not _is_int(qty) or qty <= 0:
            raise ValueError("event must be a non-empty str and qty an int > 0")
        with self._lock:
            self._seats[event] = self._seats.get(event, 0) + qty

    def free(self, event):
        if not isinstance(event, str):
            return 0
        with self._lock:
            return self._seats.get(event, 0) - self._taken(event, self._clock())

    def hold(self, hold_id, event, qty, ttl):
        if (not _is_name(hold_id) or not _is_name(event) or not _is_int(qty) or qty <= 0
                or isinstance(ttl, bool) or not isinstance(ttl, numbers.Real)
                or math.isnan(ttl) or ttl <= 0):
            raise ValueError("invalid hold arguments")
        with self._lock:
            now = self._clock()
            self._sweep(now)
            cur = self._holds.get(hold_id)
            if cur is not None:
                if cur[0] == event and cur[1] == qty:
                    return True  # repeat: no new hold, no notify (once per real state change)
                raise ValueError("hold_id already in use with different event or qty")
            if self._seats.get(event, 0) - self._taken(event, now) < qty:
                return False
            self._holds[hold_id] = [event, qty, now + ttl, False]
            try:
                self._emit("held", hold_id, event, qty)
            except BaseException:
                self._holds.pop(hold_id, None)
                raise
            return True

    def confirm(self, hold_id):
        if not isinstance(hold_id, str):
            return False
        with self._lock:
            now = self._clock()
            self._sweep(now)
            h = self._holds.get(hold_id)
            if h is None:
                return False
            if h[3]:
                return True  # already confirmed: nothing changed, no notify
            h[3] = True
            try:
                self._emit("confirmed", hold_id, h[0], h[1])
            except BaseException:
                h[3] = False
                raise
            return True

    def cancel(self, hold_id):
        if not isinstance(hold_id, str):
            return False
        with self._lock:
            now = self._clock()
            self._sweep(now)
            h = self._holds.get(hold_id)
            if h is None or h[3]:
                return False
            del self._holds[hold_id]
            try:
                self._emit("cancelled", hold_id, h[0], h[1])
            except BaseException:
                self._holds[hold_id] = h
                raise
            return True
