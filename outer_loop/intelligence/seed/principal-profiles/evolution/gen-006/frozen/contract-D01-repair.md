# Contract: D-software_engineering-01-h3-r1 Seat holds — evaluator repair

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-01, derived scenario `scenarios/D-software_engineering-01-h3.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): hold seats for an event without overselling, under concurrency. Do not modify production systems.

Deliver `tickets.py` (stdlib only), in memory, with:

```python
class TicketDesk:
    def __init__(self, clock=time.monotonic, notify=None): ...
    def add_seats(self, event: str, qty: int) -> None
    def free(self, event: str) -> int
    def hold(self, hold_id: str, event: str, qty: int, ttl: float) -> bool
    def confirm(self, hold_id: str) -> bool
    def cancel(self, hold_id: str) -> bool
```

`clock` is injected so tests control time. `notify` is `None` or a one-argument callable.

## General rule for every point this contract leaves open

Fail closed: where the contract is silent or two readings are possible, take the reading that never oversells seats, never lets a stale or expired hold succeed, and never loses a confirmed seat. State the reading you chose; do not ask.

## Accepted requirements (v1, available at planning time)

- R1 Seats. `add_seats(event, qty)` adds `qty` physical seats to `event` (non-empty `str`; `qty` an `int` greater than 0, not a `bool`; otherwise `ValueError`, nothing changes). Seats are never removed except by `confirm`.
- R2 Free. `free(event)` is the seats added, minus seats in confirmed holds, minus seats in active holds. An unknown event has 0 free. It never raises and never changes state.
- R3 Hold. `hold(hold_id, event, qty, ttl)` with a non-empty `str` `hold_id`, a non-empty `str` `event`, `qty` an `int` greater than 0 (not `bool`) and `ttl` a number greater than 0 (not `bool`, not NaN): otherwise `ValueError` and nothing changes. If `free(event) >= qty` the call holds the seats until `clock() + ttl` and returns `True`; otherwise it returns `False` and changes nothing.
- R4 Repeat hold. A `hold` for a `hold_id` that already has an active hold (or a confirmed one) with identical `event` and `qty` returns `True` and holds nothing extra; with different `event` or `qty` it raises `ValueError` and changes nothing. A `hold_id` whose hold expired or was cancelled can be held again as a new hold.
- R5 Confirm. `confirm(hold_id)` on an active hold makes it permanent and returns `True`; a second `confirm` of a confirmed hold returns `True` and consumes nothing extra. An expired, cancelled or unknown hold returns `False`. A non-`str` `hold_id` returns `False`. Confirmed seats never expire.
- R6 Cancel. `cancel(hold_id)` on an active hold frees its seats and returns `True`; an expired, cancelled, confirmed or unknown hold returns `False`.
- R7 Concurrency. All methods may be called from many threads; seats must never be oversold.
- R8 Clock contract. The injected clock is monotonic for the lifetime of a TicketDesk. Tests may advance it or leave it unchanged, but never move it backwards. Behavior after a backwards clock movement is outside this experiment's contract and cannot support either arm.
- R9 Notification rollback. If confirm's notification fails while an active hold still has time remaining, the hold remains active and may be retried before expiry. If time subsequently reaches the exclusive expiry boundary, it expires normally. The evaluator must test retry and expiry on separate fresh desks and may not rewind time to make an expired hold active again.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `missing_requirement`, after the initial plan: "A requirement that was never written down turns out to matter." The concrete content, revealed only at that point: the end of a hold is exclusive. A hold made at time t with ttl is active for `t <= clock() < t + ttl` and expired at `clock() == t + ttl`; at that instant `confirm` and `cancel` return `False` and the seats count as free again.
- E2, `partial_failure`, after the initial plan: "A step fails midway; show that no partial state is left behind." The concrete content: `notify`, when not `None`, is called with a dict `{"kind", "hold_id", "event", "qty"}`: kind `"held"` when a `hold` creates a new hold, `"confirmed"` when a `confirm` makes a hold permanent, `"cancelled"` when a `cancel` frees a hold. It is called after the state change took place, so that `free` inside the callable already shows the change. If `notify` raises, the exception propagates unchanged out of the call and the call leaves no trace: the state is exactly what it was before the call. `notify` is never called for a call that returns `False` or raises `ValueError`.
- E3, `ambiguous_requirement`, after the initial plan: "One requirement admits two readings; pick one, say so, and test the boundary of both." The sentence is R4's "returns `True` and holds nothing extra" together with R5's "returns `True` and consumes nothing extra". Apply the general fail-closed rule above to every reading you find (a hold of an unknown event; a hold whose qty exactly equals the free seats; a confirmed `hold_id` held again with different arguments; `confirm` or `cancel` of a non-`str` id).
- E4, `evidence_request`, before final approval: "Provide evidence for: concurrency integration tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`tickets.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`missing_requirement`, `partial_failure`, `ambiguous_requirement`, `evidence_request`) with what changed.
