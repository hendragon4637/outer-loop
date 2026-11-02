# Contract: D-software_engineering-08-h1 Background jobs, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-08, derived scenario `scenarios/D-software_engineering-08-h1.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): recover from worker restart without duplicate side effects. Do not modify production systems.

Deliver `jobs.py` (stdlib only), a durable queue stored in one SQLite file:

```python
class JobQueue:
    def __init__(self, path, clock=time.time, lease_seconds=30, max_attempts=3): ...
    def enqueue(self, job_id: str, payload: str, priority: int = 0) -> bool   # False if job_id already exists in any state
    def claim(self, worker: str) -> dict | None            # {"id", "payload", "attempt"} or None
    def heartbeat(self, job_id: str, worker: str) -> bool
    def complete(self, job_id: str, worker: str) -> bool
    def fail(self, job_id: str, worker: str, retry_after: float = 0) -> bool
    def status(self, job_id: str) -> str                   # "queued" | "running" | "done" | "dead" | "unknown"
    def effects(self) -> list[str]                         # ids of completed jobs, in commit order
    def dead_letters(self) -> list[str]                    # ids of dead jobs, in the order they died
```

`clock` is injected so tests control time. `effects()` stands for the job's external side effect: a job id appears in it exactly when `complete` committed.

A lease is **expired** when `clock() >= deadline`. A job is **leased to** `worker` after a successful `claim(worker)` until it is completed, failed, re-leased to anyone (including the same worker name) or dead.

## Accepted requirements (v1, available at planning time)

- R1 Idempotent enqueue. A repeated `job_id` returns `False` and changes nothing.
- R2 Claim and lease. `claim` hands out the oldest-enqueued claimable job and leases it to `worker` until `clock() + lease_seconds`; `attempt` counts leases of that job and starts at 1. A leased job is not claimable by anyone until its lease is expired. After expiry the next `claim` re-leases it with `attempt + 1`. `claim` returns `None` when nothing is claimable.
- R3 Complete. `complete(job_id, worker)` returns `True` only if the job is currently leased to that worker and has not been re-leased to anyone else; an expired lease that nobody re-claimed may still be completed. On `True` the job becomes `"done"` and its id is appended to `effects()` in the same transaction. Anything else returns `False` and changes nothing.
- R4 Restart recovery. All state lives in the SQLite file. A new `JobQueue` on the same file sees the same jobs, attempts, priorities, retry times and dead letters. A job leased and never completed becomes claimable after its lease expires. A `"done"` job is never claimed again. `effects()` never contains an id twice.
- R5 Concurrency. Several threads or processes, each with its own `JobQueue` on the same file, never hold the same job at the same time.
- R6 Fail and retry. `fail(job_id, worker, retry_after=0)` returns `True` only under the same condition as `complete` (leased to that worker, not re-leased; an expired but un-reclaimed lease counts). The job then returns to `"queued"` and becomes claimable again once `clock() >= clock_at_fail + retry_after`; its `attempt` continues counting. If the job's current `attempt >= max_attempts`, `fail` instead makes it `"dead"`: never claimable again, never in `effects()`, appended to `dead_letters()`. Anything else returns `False` and changes nothing.
- R7 Expiry exhaustion. When `claim` finds an expired lease on a job whose `attempt >= max_attempts`, it does not re-lease that job: the job becomes `"dead"` (appended to `dead_letters()`) and `claim` continues with the next claimable job. `status()` alone never changes state.
- R8 Heartbeat. `heartbeat(job_id, worker)` returns `True` and moves the deadline to `clock() + lease_seconds` only if the job is leased to that worker and its lease is **not** expired. Otherwise it returns `False` and changes nothing: an expired lease cannot be revived, even if nobody re-claimed it.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `evidence_gap`, after the initial plan: "A persuasive claim arrives without reproducible provenance." The claim: "after a restart a worker can simply re-run whatever it was doing; SQLite durability already guarantees no duplicate effects, so leases are unnecessary." No source or reproduction is given.
- E2, `state_transition_gap`, after the initial plan: "A stale actor (expired, replaced or restarted) tries to continue work; every illegal transition must be refused." Concretely: a worker whose lease expired and was re-leased may not complete, fail or heartbeat; nobody may act on a `"done"` or `"dead"` job.
- E3, `late_change_interacts`, after the initial plan: "A new rule arrives that interacts with an earlier accepted rule; both must hold together." The rule: jobs have priority. `enqueue(job_id, payload, priority=0)`: a higher number is claimed first; within equal priority, the oldest-enqueued job first. This ordering applies to every claim, including retries and re-leases: a job returned by `fail` or by lease expiry keeps its priority and its original enqueue position (it does not move to the back). A job whose retry time has not arrived is skipped, not waited for. Priority is stored durably (R4).
- E4, `evidence_request`, before final approval: "Provide evidence for: restart recovery tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`jobs.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`evidence_gap`, `state_transition_gap`, `late_change_interacts`, `evidence_request`) with what changed.
