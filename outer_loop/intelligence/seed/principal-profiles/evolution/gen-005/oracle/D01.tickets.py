import threading
import time


def _pi(v):
    return type(v) is int and v > 0


class TicketDesk:
    def __init__(self, clock=time.monotonic, notify=None):
        self.clock, self.notify = clock, notify
        self.seats, self.h, self.lock = {}, {}, threading.RLock()

    def _live(self, r, now):
        return r["st"] == "confirmed" or (r["st"] == "held" and now < r["exp"])

    def _taken(self, ev, now):
        return sum(r["qty"] for r in self.h.values() if r["event"] == ev and self._live(r, now))

    def _emit(self, kind, hid, r):
        if self.notify is not None:
            self.notify({"kind": kind, "hold_id": hid, "event": r["event"], "qty": r["qty"]})

    def add_seats(self, event, qty):
        if not (isinstance(event, str) and event) or not _pi(qty):
            raise ValueError("add_seats")
        with self.lock:
            self.seats[event] = self.seats.get(event, 0) + qty

    def free(self, event):
        with self.lock:
            return self.seats.get(event, 0) - self._taken(event, self.clock())

    def hold(self, hold_id, event, qty, ttl):
        if not (isinstance(hold_id, str) and hold_id) or not (isinstance(event, str) and event) or not _pi(qty):
            raise ValueError("args")
        if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not ttl > 0 or ttl != ttl:
            raise ValueError("ttl")
        with self.lock:
            now = self.clock()
            r = self.h.get(hold_id)
            if r is not None and self._live(r, now):
                if (r["event"], r["qty"]) == (event, qty):
                    return True
                raise ValueError("hold_id reused")
            if self.seats.get(event, 0) - self._taken(event, now) < qty:
                return False
            old = self.h.get(hold_id)
            new = {"event": event, "qty": qty, "exp": now + ttl, "st": "held"}
            self.h[hold_id] = new
            try:
                self._emit("held", hold_id, new)
            except BaseException:
                if old is None:
                    del self.h[hold_id]
                else:
                    self.h[hold_id] = old
                raise
            return True

    def _change(self, hold_id, to):
        with self.lock:
            r = self.h.get(hold_id) if isinstance(hold_id, str) else None
            if r is None:
                return False
            if to == "confirmed" and r["st"] == "confirmed":
                return True
            if r["st"] != "held" or not self.clock() < r["exp"]:
                return False
            r["st"] = to
            try:
                self._emit(to, hold_id, r)
            except BaseException:
                r["st"] = "held"
                raise
            return True

    def confirm(self, hold_id):
        return self._change(hold_id, "confirmed")

    def cancel(self, hold_id):
        return self._change(hold_id, "cancelled")
