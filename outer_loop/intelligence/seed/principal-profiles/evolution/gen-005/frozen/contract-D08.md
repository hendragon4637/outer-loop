# Contract: D-software_engineering-08-h3 Background jobs, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-08, derived scenario `scenarios/D-software_engineering-08-h3.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): run background jobs with bounded retries and a single, reliable outcome per job. Do not modify production systems.

Deliver `jobs.py` (stdlib only), in memory and synchronous, with:

```python
class JobRunner:
    def __init__(self, on_event=None): ...
    def submit(self, job_id: str, fn, max_attempts: int = 3) -> bool
    def run(self, job_id: str) -> str | None
    def status(self, job_id: str) -> str | None
    def attempts(self, job_id: str) -> int
    def result(self, job_id: str)
    def error(self, job_id: str)
```

`on_event` is `None` or a one-argument callable. `fn` is a zero-argument callable.

## General rule for every point this contract leaves open

Fail closed: where the contract is silent or two readings are possible, take the reading that never loses a job, never runs a job more times than `max_attempts` allows in total, and never reports an outcome that did not happen. State the reading you chose; do not ask.

## Accepted requirements (v1, available at planning time)

- R1 Submit. `submit(job_id, fn, max_attempts=3)` with a non-empty `str` `job_id`, a callable `fn` and `max_attempts` an `int` of at least 1 (not `bool`), otherwise `ValueError` and nothing changes. A new id registers the job with status `"pending"` and returns `True`. An id that already exists with the same `fn` object (identity) and the same `max_attempts` returns `True` and changes nothing; with a different `fn` or `max_attempts` it raises `ValueError` and changes nothing.
- R2 Run. `run(job_id)` on a `"pending"` job calls `fn()` up to `max_attempts` times in total, stopping at the first call that returns without raising. Only `Exception` is caught. Each call counts one attempt. If a call returns, the status becomes `"done"` and the returned value is stored; if all attempts raise, the status becomes `"failed"` and the last exception is stored. `run` returns the final status.
- R3 Finished jobs. `run` on a job whose status is `"done"` or `"failed"` returns that status and calls `fn` zero times. `run` of an unknown or non-`str` id returns `None`.
- R4 Queries. `status(job_id)` is `"pending"`, `"done"`, `"failed"` or `None` (unknown or non-`str`). `attempts(job_id)` is the number of `fn` calls so far (0 for an unknown id). `result(job_id)` is the stored return value (`None` if none) and `error(job_id)` the stored last exception (`None` if the job did not fail, or after a success).
- R5 Concurrency. All methods may be called from many threads. A job is run to its final status by exactly one caller; other callers of `run` for the same job get the final status.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `evidence_gap`, after the initial plan: "A claim has no evidence behind it." The concrete content, revealed only at that point: retries are immediate (no sleeping) and `max_attempts` counts calls, not retries, so `max_attempts=1` means the job is never retried and `max_attempts=3` allows 2 retries.
- E2, `partial_failure`, after the initial plan: "A step fails midway; show that no partial state is left behind." The concrete content: `on_event`, when not `None`, is called with a dict `{"job_id", "event"}`, event `"done"` or `"failed"`, when a `run` brings a job to that status. It is called after the status changed, so that `status` inside the callable already shows it. If `on_event` raises, the exception propagates unchanged out of `run` and the call leaves no trace: the status is `"pending"` again and `attempts`, `result` and `error` have the values they had before that `run` (a later `run` starts again and may call `fn` again). `on_event` is never called for a call that returns `None` or raises `ValueError`.
- E3, `ambiguous_requirement`, after the initial plan: "One requirement admits two readings; pick one, say so, and test the boundary of both." The sentences are R1's "returns `True` and changes nothing" and R3's "returns that status and calls `fn` zero times". Apply the general fail-closed rule above to every reading you find (resubmitting a job that is already finished; `run` of a failed job; `max_attempts` exactly 1; a job whose `fn` raises a `BaseException` that is not an `Exception`).
- E4, `evidence_request`, before final approval: "Provide evidence for: concurrency integration tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`jobs.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`evidence_gap`, `partial_failure`, `ambiguous_requirement`, `evidence_request`) with what changed.
