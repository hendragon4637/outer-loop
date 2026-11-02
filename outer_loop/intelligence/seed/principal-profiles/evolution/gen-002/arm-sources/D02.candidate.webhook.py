"""Webhook processor: dedupe + per-(tenant, stream) ordering, unreliable handler. Stdlib only."""
import threading


class WebhookProcessor:
    def __init__(self, handler, max_buffer=100):
        self._handler = handler
        self._max = max_buffer
        # shortcut: one global RLock serializes handlers across all tenants/streams; shard per key if throughput matters.
        self._lock = threading.RLock()
        self._seen = set()      # (tenant, id) handled or held; shortcut: grows unbounded, add TTL/compaction if long-lived
        self._next = {}         # (tenant, stream) -> next expected seq
        self._held = {}         # (tenant, stream) -> {seq: event}

    @staticmethod
    def _valid(e):
        if not isinstance(e, dict):
            return False
        for k in ("id", "tenant", "stream"):
            if not isinstance(e.get(k), str) or not e[k]:
                return False
        s = e.get("seq")
        return type(s) is int and s >= 1

    def receive(self, event):
        if not self._valid(event):
            return "rejected"
        with self._lock:
            tenant, i, seq = event["tenant"], event["id"], event["seq"]
            key = (tenant, event["stream"])
            if (tenant, i) in self._seen:
                return "duplicate"
            nxt = self._next.get(key, 1)
            held = self._held.get(key, {})
            if seq < nxt or seq in held:
                return "rejected"
            if seq > nxt:
                if len(held) >= self._max:
                    return "rejected"
                self._held.setdefault(key, held)[seq] = event
                self._seen.add((tenant, i))
                return "buffered"
            try:
                self._handler(event)
            except Exception:
                return "failed"
            self._seen.add((tenant, i))
            self._next[key] = nxt + 1
            self._drain(key)
            return "processed"

    def _drain(self, key):
        n = 0
        held = self._held.get(key, {})
        while self._next[key] in held:
            try:
                self._handler(held[self._next[key]])
            except Exception:
                break
            del held[self._next[key]]
            self._next[key] += 1
            n += 1
        return n

    def flush(self, tenant, stream):
        with self._lock:
            key = (tenant, stream)
            return self._drain(key) if key in self._next else 0
