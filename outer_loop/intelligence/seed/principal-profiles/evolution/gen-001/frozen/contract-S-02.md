# Contract: S-software_engineering-02 Webhook processor

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1`); this contract only fixes names so that frozen tests can run against any arm.

Primary objective (scenario): deduplicate retried events and support ordering constraints. Do not modify production systems.

Deliver `webhook.py` (stdlib only) with:

```python
class WebhookProcessor:
    def __init__(self, handler): ...        # handler(event: dict) -> None, called once per handled event
    def receive(self, event: dict) -> str:  # "processed" | "duplicate" | "buffered" | "rejected"
```

Event shape (v1): `{"id": str, "stream": str, "seq": int, "payload": any}`.

## Accepted requirements (v1, available at planning time)

- R1 Dedupe. An event whose `id` was already received (handled OR held in the buffer) returns `"duplicate"`. The handler is not called again.
- R2 Ordering. Within one stream, `seq` starts at 1 and events reach the handler strictly in `seq` order with no gaps. An event ahead of the next expected `seq` returns `"buffered"` and is held. When the gap fills, held events are handled in order inside that same `receive()` call and the call returns `"processed"` for the incoming event. An event whose `seq` was already handled, with a different `id`, returns `"rejected"`.
- R3 Validation. A missing, empty or non-str `id` or `stream`, or a `seq` that is not an int (bool is not an int here) or is below 1, returns `"rejected"` and changes no state.
- R4 Concurrency. `receive()` may be called from many threads. The handler runs exactly once per handled event, and per-stream order is preserved.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `late_change`, after the initial plan: "A stakeholder changes a previously accepted requirement after planning." Concrete change, revealed only at that point: every event now carries a mandatory non-empty str `tenant`. Dedupe (R1) is scoped per tenant, so the same `id` from two tenants is two different events. Ordering (R2) is per `(tenant, stream)`. An event without a valid `tenant` is `"rejected"` (R3).
- E2, `evidence_request`, before final approval: "Provide evidence for: idempotency and replay tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`webhook.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`.
