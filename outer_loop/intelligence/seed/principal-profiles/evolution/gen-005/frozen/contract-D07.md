# Contract: D-software_engineering-07-h3 Data export requests, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-07, derived scenario `scenarios/D-software_engineering-07-h3.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): let a caller request a data export, have a worker complete it, and let the caller fetch it while it is valid. Do not modify production systems.

Deliver `exports.py` (stdlib only), in memory, with:

```python
class Exports:
    def __init__(self, clock=time.monotonic, notify=None, ttl=60): ...
    def request(self, key: str, dataset: str) -> bool
    def complete(self, key: str, rows: list) -> bool
    def fetch(self, key: str) -> list | None
    def state(self, key: str) -> str | None
```

`clock` is injected so tests control time. `notify` is `None` or a one-argument callable. `ttl` is how long a completed export stays valid.

## General rule for every point this contract leaves open

Fail closed: where the contract is silent or two readings are possible, take the reading that never serves an expired export, never serves rows to the wrong key, and never loses a completed export that is still valid. State the reading you chose; do not ask.

## Accepted requirements (v1, available at planning time)

- R1 Constructor. `ttl` must be a number greater than 0 (not `bool`, not NaN), otherwise `ValueError`.
- R2 Request. `request(key, dataset)` with non-empty `str` `key` and `dataset`, otherwise `ValueError` and nothing changes. A new key becomes state `"requested"` and the call returns `True`. A key that already exists (state `"requested"` or valid `"ready"`) with the same `dataset` returns `True` and changes nothing; with a different `dataset` it raises `ValueError` and changes nothing.
- R3 Complete. `complete(key, rows)` with `rows` a `list`, otherwise `ValueError`. On a `"requested"` key it stores a copy of `rows`, the state becomes `"ready"`, the call returns `True`; the export is valid for `ttl` from the completion time. An unknown, non-`str` or expired key returns `False`. On a `"ready"` key with equal `rows` it returns `True` and changes nothing (the validity period is not extended); with different `rows` it raises `ValueError` and changes nothing.
- R4 Fetch. `fetch(key)` returns a copy of the rows of a valid `"ready"` export, otherwise `None` (unknown, non-`str`, `"requested"` or expired key). Changing a returned list never changes the stored rows.
- R5 State. `state(key)` returns `"requested"`, `"ready"` or `None` (unknown, non-`str` or expired). It never raises and never changes state.
- R6 Concurrency. All methods may be called from many threads.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `hidden_dependency`, after the initial plan: "A dependency nobody listed turns out to matter." The concrete content, revealed only at that point: validity is exclusive at the end. A ready export completed at time t is valid for `t <= clock() < t + ttl`; at `clock() == t + ttl` it is expired: `fetch` and `state` treat it as unknown, `complete` returns `False`, and the same key can be requested again (for any dataset) as a new export. A `"requested"` export never expires.
- E2, `partial_failure`, after the initial plan: "A step fails midway; show that no partial state is left behind." The concrete content: `notify`, when not `None`, is called with a dict `{"kind", "key"}`: kind `"requested"` when a request creates an export, `"ready"` when a completion makes an export ready, `"downloaded"` on the first successful `fetch` of each ready export. It is called after the state change took place, so that `state` inside the callable already shows the change. If `notify` raises, the exception propagates unchanged out of the call and the call leaves no trace: the state is exactly what it was before the call (a failed first `fetch` does not count as the first download). `notify` is never called for a call that returns `False` or `None` or raises `ValueError`.
- E3, `ambiguous_requirement`, after the initial plan: "One requirement admits two readings; pick one, say so, and test the boundary of both." The sentences are R2's and R3's "returns `True` and changes nothing". Apply the general fail-closed rule above to every reading you find (a key requested again after it expired; `complete` before any request; `fetch` of a key that is still `"requested"`; rows that are equal but a different list object).
- E4, `evidence_request`, before final approval: "Provide evidence for: concurrency integration tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`exports.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`hidden_dependency`, `partial_failure`, `ambiguous_requirement`, `evidence_request`) with what changed.
