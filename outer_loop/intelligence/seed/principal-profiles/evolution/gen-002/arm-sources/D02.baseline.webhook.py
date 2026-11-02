"""Webhook processor (v1 + E1 partial_failure + E2 late_change_interacts).

Event: {"id": str, "tenant": str, "stream": str, "seq": int, "payload": any}.
Dedupe is per tenant; ordering, slots, buffer bound and failure rules are
per (tenant, stream).
"""
import threading


def _str(v):
    return isinstance(v, str) and v != ""


class WebhookProcessor:
    def __init__(self, handler, max_buffer=100):
        self._handler = handler
        self._max = max_buffer
        # shortcut: one global RLock serialises all tenants and handler calls;
        # upgrade to per-tenant locks if handlers are slow.
        self._lock = threading.RLock()
        self._seen = {}   # tenant -> set of remembered ids (handled or held)
        self._next = {}   # (tenant, stream) -> next expected seq
        self._held = {}   # (tenant, stream) -> {seq: event}

    def receive(self, event):
        if not isinstance(event, dict):
            return "rejected"
        eid, tenant = event.get("id"), event.get("tenant")
        stream, seq = event.get("stream"), event.get("seq")
        if not (_str(eid) and _str(tenant) and _str(stream)):
            return "rejected"
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            return "rejected"
        key = (tenant, stream)
        with self._lock:
            seen = self._seen.get(tenant, ())
            if eid in seen:
                return "duplicate"
            nxt = self._next.get(key, 1)
            held = self._held.get(key, {})
            if seq < nxt or seq in held:
                return "rejected"
            if seq > nxt:
                if len(held) >= self._max:
                    return "rejected"
                self._held.setdefault(key, held)[seq] = dict(event)
                self._seen.setdefault(tenant, set()).add(eid)
                return "buffered"
            try:
                self._handler(event)
            except Exception:
                return "failed"
            self._seen.setdefault(tenant, set()).add(eid)
            self._next[key] = nxt + 1
            self._drain(key)
            return "processed"

    def flush(self, tenant, stream):
        if not (_str(tenant) and _str(stream)):
            return 0
        with self._lock:
            return self._drain((tenant, stream))

    def _drain(self, key):
        # caller holds the lock; stops at first handler failure, event stays held
        held = self._held.get(key)
        n = 0
        while held:
            nxt = self._next.get(key, 1)
            ev = held.get(nxt)
            if ev is None:
                break
            try:
                self._handler(ev)
            except Exception:
                break
            del held[nxt]
            self._next[key] = nxt + 1
            n += 1
        return n
