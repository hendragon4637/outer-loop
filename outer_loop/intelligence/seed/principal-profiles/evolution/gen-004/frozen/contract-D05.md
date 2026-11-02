# Contract: D-software_engineering-05-h2 Feature flag rollout, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-05, derived scenario `scenarios/D-software_engineering-05-h2.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): roll a feature out to a percentage of users with stable assignment, dependencies between flags, a kill switch, and state that survives a restart and a rollback. Do not modify production systems.

Deliver `flags.py` (stdlib only), in memory, with:

```python
class FlagStore:
    def __init__(self): ...
    def define(self, name, rollout=0, enabled=True, depends_on=None, allow=(), deny=()) -> None
    def set_rollout(self, name, rollout) -> float | int      # returns the previous rollout
    def set_enabled(self, name, enabled) -> bool             # returns the previous value
    def remove(self, name) -> None
    def evaluate(self, name, user_id) -> bool
    def snapshot(self) -> dict
    def load(self, snap: dict) -> None
```

## General rule for every point this contract leaves open

Fail closed: where the contract is silent or two readings are possible, take the reading that grants access less, refuses a change that could leave dangling references, and never turns a feature on for a user who might not be meant to have it. State the reading you chose; do not ask.

## Accepted requirements (v1, available at planning time)

- R1 Define. `define` creates or replaces (all fields at once) the flag `name` (non-empty `str`). `rollout` is a number from 0 to 100 inclusive (not a `bool`; NaN is invalid); `enabled` is a `bool`; `depends_on` is `None` or the name of a flag that is already defined and is not `name` itself; `allow` and `deny` are iterables (not a `str` or `bytes`) of non-empty `str` user ids. Anything else raises `ValueError` and changes nothing. A definition that would make the dependency chain circular raises `ValueError` and changes nothing.
- R2 Evaluate. `evaluate(name, user_id)` returns a `bool` and never raises. An unknown flag, or a `user_id` that is not a non-empty `str`, gives `False`. Otherwise the flag is on for the user only if all of these hold, checked in this order: the flag is `enabled` (the kill switch: when `False`, nobody gets it, not even users in `allow`); the user is not in `deny`; the user is in `allow` or the user's bucket is below the threshold; and, if `depends_on` is set, the dependency is itself on for the same user by these same rules (recursively).
- R3 Stable bucketing. The bucket of a user for a flag is `int(sha256(f"{name}:{user_id}".encode()).hexdigest()[:8], 16) % 10000` and the threshold is `round(rollout * 100)`; the user passes the percentage rule when `bucket < threshold`. The result must be identical in every process and after every restart (do not use Python's `hash()`). Raising `rollout` therefore only ever turns the flag on for more users, never off for a user who had it.
- R4 Changes. `set_rollout(name, rollout)` and `set_enabled(name, enabled)` validate like `define`, raise `ValueError` for an unknown flag or an invalid value (changing nothing), and return the previous value so that the caller can roll back. `remove(name)` deletes a flag.
- R5 Snapshot and load. `snapshot()` returns a JSON-serializable `dict` `{"version": 1, "flags": {name: {"rollout", "enabled", "depends_on", "allow", "deny"}}}` with `allow` and `deny` as sorted lists; changing the returned dict never changes the store. `load(snap)` replaces the whole store with the snapshot; a store loaded from `json.loads(json.dumps(store.snapshot()))` evaluates exactly like the original for every flag and user.
- R6 Concurrency. All methods may be called from many threads; `evaluate` always sees a complete, consistent set of flags.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `handoff_restart`, after the initial plan: "The process restarts mid-rollout and a different operator takes over." The concrete content, revealed only at that point: nothing may live only in the process. `snapshot` and `load` (R5) carry every setting; bucketing (R3) is recomputed from the formula and nothing else; an operator who restores a snapshot taken before a `set_rollout` gets the earlier behavior exactly.
- E2, `ambiguous_requirement`, after the initial plan: "One requirement admits two readings; pick one, say so, and test the boundary of both." Apply the general fail-closed rule above to every reading you find, at least for: a user listed in both `allow` and `deny`; `remove` of a flag that another flag depends on; `remove` of a flag that does not exist; and a `load` whose snapshot is partly invalid.
- E3, `boundary_audit`, before final approval: "Reviewer asks which limits are inclusive, which exclusive, and what happens at limit-1, limit and limit+1." The concrete content: `rollout` 0 and 100 are valid and -0.01 and 100.01 are not; at `rollout` 0 only `allow` users (when enabled and not denied) get the flag; at 100 every user who is not denied and whose dependency is on gets it; a user whose bucket equals the threshold does not pass the percentage rule, the user whose bucket is threshold - 1 does.
- E4, `evidence_request`, before final approval: "Provide evidence for: compatibility and rollback tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`flags.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`handoff_restart`, `ambiguous_requirement`, `boundary_audit`, `evidence_request`) with what changed.
