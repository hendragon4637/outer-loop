# Contract: D-software_engineering-01-h2 Inventory reservation service, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-01, derived scenario `scenarios/D-software_engineering-01-h2.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): reserve stock for orders without overselling, under concurrency, with all-or-nothing multi-item reservations. Do not modify production systems.

Deliver `inventory.py` (stdlib only), in memory, with:

```python
class Inventory:
    def __init__(self, clock=time.monotonic, audit=None): ...
    def add_stock(self, sku: str, qty: int) -> None
    def available(self, sku: str) -> int
    def reserve(self, order_id: str, items: dict[str, int], ttl: float) -> bool
    def commit(self, order_id: str) -> bool
    def release(self, order_id: str) -> bool
```

`clock` is injected so tests control time. `audit` is `None` or a one-argument callable.

## General rule for every point this contract leaves open

Fail closed: where the contract is silent or two readings are possible, take the reading that never oversells stock, never lets a stale or expired claim succeed, and never loses a committed unit. State the reading you chose; do not ask.

## Accepted requirements (v1, available at planning time)

- R1 Stock. `add_stock(sku, qty)` adds `qty` physical units of `sku` (non-empty `str`; `qty` an `int` greater than 0, and not a `bool`; otherwise `ValueError`, nothing changes). Units are never removed except by `commit`.
- R2 Available. `available(sku)` is the physical units added, minus units in committed orders, minus units held by active reservations. An unknown sku has 0 available. It never raises and never changes state.
- R3 Reserve. `reserve(order_id, items, ttl)` with a non-empty `str` `order_id`, a non-empty `dict` of non-empty `str` sku to `int` qty greater than 0 (not `bool`), and `ttl` a number greater than 0 (not `bool`, not NaN): otherwise `ValueError` and nothing changes. If every line has enough available stock the call holds all lines until `clock() + ttl` and returns `True`; if any line is short it returns `False` and changes nothing at all (all-or-nothing).
- R4 Idempotent retry. A `reserve` for an `order_id` that already has an active reservation (or a committed order) with identical `items` returns `True` and holds nothing extra; with different `items` it raises `ValueError` and changes nothing. An `order_id` whose reservation expired or was released can be reserved again as a new reservation.
- R5 Commit. `commit(order_id)` on an active reservation makes it permanent and returns `True`; a second `commit` of a committed order returns `True` and consumes nothing extra. An expired, released or unknown order returns `False`. A non-`str` `order_id` returns `False`. Committed units are never released and never expire.
- R6 Release. `release(order_id)` on an active reservation frees its units and returns `True`; an expired, released, committed or unknown order returns `False`.
- R7 Concurrency. All methods may be called from many threads; stock must never be oversold.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `missing_requirement`, after the initial plan: "A requirement that was never written down turns out to matter." The concrete content, revealed only at that point: the end of a reservation is exclusive. A reservation made at time t with ttl is active for `t <= clock() < t + ttl` and expired at `clock() == t + ttl`; at that instant `commit` and `release` return `False` and the units count as available again.
- E2, `partial_failure`, after the initial plan: "A step fails midway; show that no partial state is left behind." The concrete content: `audit`, when not `None`, is called once per line of a successful reservation (a dict `{"order_id", "sku", "qty"}`), in the dict's iteration order, after the stock check passed and while the reservation is already held. If `audit` raises, the exception propagates unchanged out of `reserve` and the call leaves no trace: nothing is held for any line of that order, any earlier reservation of the same `order_id` stays exactly as it was, and the same `order_id` can be reserved again. `audit` is never called for a call that returns `False` or raises `ValueError`.
- E3, `ambiguous_requirement`, after the initial plan: "One requirement admits two readings; pick one, say so, and test the boundary of both." The sentence is R3's "if any line is short it returns `False`". Apply the general fail-closed rule above to every reading you find (a sku that was never added; a line whose qty exactly equals the available units; a reserve of an `order_id` that is committed with different items; `commit` or `release` of a non-`str` `order_id`).
- E4, `evidence_request`, before final approval: "Provide evidence for: concurrency integration tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`inventory.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`missing_requirement`, `partial_failure`, `ambiguous_requirement`, `evidence_request`) with what changed.
