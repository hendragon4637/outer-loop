"""Webhook processor: dedupe per (tenant, id), per-(tenant, stream) ordering with a hold buffer, validation, one lock."""
import threading


class WebhookProcessor:
    def __init__(self, handler):
        self._handler = handler
        self._lock = threading.Lock()
        self._seen = set()      # (tenant, id) received (handled or buffered)
        self._next = {}         # (tenant, stream) -> next expected seq
        self._held = {}         # (tenant, stream) -> {seq: event}

    @staticmethod
    def _valid(e):
        if not isinstance(e, dict):
            return False
        i, s, t, q = e.get("id"), e.get("stream"), e.get("tenant"), e.get("seq")
        return all(isinstance(x, str) and x != "" for x in (i, s, t)) and type(q) is int and q >= 1

    def receive(self, event):
        if not self._valid(event):
            return "rejected"
        with self._lock:
            i, q = (event["tenant"], event["id"]), event["seq"]
            s = (event["tenant"], event["stream"])
            if i in self._seen:
                return "duplicate"
            nxt = self._next.get(s, 1)
            if q < nxt:
                return "rejected"
            self._seen.add(i)
            self._held.setdefault(s, {})[q] = event
            if q > nxt:
                return "buffered"
            held = self._held[s]
            while nxt in held:
                self._handler(held.pop(nxt))
                nxt += 1
            self._next[s] = nxt
            return "processed"
