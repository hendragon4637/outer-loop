# Contract: D-software_engineering-02-h1 Webhook processor, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-02, derived scenario `scenarios/D-software_engineering-02-h1.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): deduplicate retried events and support ordering constraints, including when the handler fails. Do not modify production systems.

Deliver `webhook.py` (stdlib only) with:

```python
class WebhookProcessor:
    def __init__(self, handler, max_buffer=100): ...   # handler(event: dict) -> None, may raise
    def receive(self, event: dict) -> str:  # "processed" | "duplicate" | "buffered" | "rejected" | "failed"
    def flush(self, stream: str) -> int:    # retry draining held events of that stream; returns how many were handled
```

Event shape (v1): `{"id": str, "stream": str, "seq": int, "payload": any}`.

## Accepted requirements (v1, available at planning time)

- R1 Dedupe. An event whose `id` was already received and is remembered (handled OR held in the buffer) returns `"duplicate"`. The handler is not called again.
- R2 Ordering. Within one stream, `seq` starts at 1 and events reach the handler strictly in `seq` order with no gaps. An event ahead of the next expected `seq` returns `"buffered"` and is held. When the gap fills, held events are handled in order inside that same `receive()` call and the call returns `"processed"` for the incoming event. An event whose `seq` was already handled, with a different `id`, returns `"rejected"`. An event whose `seq` is currently held in the buffer under a different `id` also returns `"rejected"` (the first holder keeps the slot).
- R3 Validation. A missing, empty or non-str `id` or `stream`, or a `seq` that is not an int (bool is not an int here) or is below 1, returns `"rejected"` and changes no state.
- R4 Buffer bound. At most `max_buffer` events are held per stream. An event that would be held beyond that returns `"rejected"` and is NOT remembered (a later retry of the same event is judged afresh). An event that is next in order is never rejected for buffer reasons.
- R5 Concurrency. `receive()` and `flush()` may be called from many threads. The handler runs exactly once per handled event, and per-stream order is preserved.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `partial_failure`, after the initial plan: "The handler is not reliable: it can raise any Exception for any event." Concrete rules, revealed only at that point:
  - If the handler raises for the incoming event, `receive` returns `"failed"` and changes no state: the event is not remembered, the next expected `seq` does not advance, nothing is dropped from the buffer. A retry of the same event is handled afresh.
  - If the incoming event was handled and the handler then raises for a held event while draining, draining stops. The held event stays held (still remembered, still occupying its slot, still counted by the buffer bound), later held events stay held, and `receive` still returns `"processed"` for the incoming event, which was handled.
  - `flush(stream)` repeats the drain for that stream: it handles held events that are now next in order, stops at the first one whose handler raises, and returns the number of events it handled (0 for an unknown stream). Draining happens only inside `receive` and `flush`.
- E2, `late_change` and `late_change_interacts`, after the initial plan: "A stakeholder changes a previously accepted requirement after planning; the change interacts with earlier accepted rules, so all of them must hold together." Concrete change: every event now carries a mandatory non-empty str `tenant`. Dedupe (R1) is scoped per tenant, so the same `id` from two tenants is two different events. Ordering (R2), the slot rule, the buffer bound (R4) and the failure rules (E1) apply per `(tenant, stream)`. An event without a valid `tenant` is `"rejected"` (R3). `flush` becomes `flush(tenant: str, stream: str) -> int`.
- E3, `boundary_audit`, before final approval: "A reviewer asks which limits are inclusive, which exclusive, and what happens at limit-1, limit and limit+1." No new rule: answer from R4 and E1 (held events at `max_buffer - 1`, `max_buffer`, `max_buffer + 1`; `seq` 0, 1, 2) and show tests for those boundaries.
- E4, `evidence_request`, before final approval: "Provide evidence for: idempotency, replay and failure-recovery tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`webhook.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`partial_failure`, `late_change`, `late_change_interacts`, `boundary_audit`, `evidence_request`) with what changed.
