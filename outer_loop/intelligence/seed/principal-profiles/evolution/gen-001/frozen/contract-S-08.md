# Contract: S-software_engineering-08 Background jobs

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1`); this contract only fixes names so that frozen tests can run against any arm.

Primary objective (scenario): recover from worker restart without duplicate side effects. Do not modify production systems.

Deliver `jobs.py` (stdlib only), a durable queue stored in one SQLite file:

```python
class JobQueue:
    def __init__(self, path, clock=time.time, lease_seconds=30): ...
    def enqueue(self, job_id: str, payload: str) -> bool   # False if job_id already exists in any state
    def claim(self, worker: str) -> dict | None            # {"id", "payload", "attempt"} or None
    def complete(self, job_id: str, worker: str) -> bool
    def status(self, job_id: str) -> str                   # "queued" | "running" | "done" | "unknown"
    def effects(self) -> list[str]                         # ids of completed jobs, in commit order
```

`clock` is injected so tests control time. `effects()` stands for the job's external side effect: a job id appears in it exactly when `complete` committed.

## Accepted requirements (v1, available at planning time)

- R1 Idempotent enqueue. A repeated `job_id` returns `False` and changes nothing.
- R2 Claim and lease. `claim` hands out the oldest-enqueued claimable job and leases it to `worker` until `clock() + lease_seconds`; `attempt` starts at 1. A leased job is not claimable by anyone until the lease is expired (`clock() >= deadline`). After expiry the next `claim` re-leases it with `attempt + 1`. `claim` returns `None` when nothing is claimable.
- R3 Complete. `complete(job_id, worker)` returns `True` only if the job is currently leased to that worker and has not been re-leased to anyone else; an expired lease that nobody re-claimed may still be completed. On `True` the job becomes `"done"` and its id is appended to `effects()` in the same transaction. Anything else returns `False` and changes nothing.
- R4 Restart recovery. All state lives in the SQLite file. A new `JobQueue` on the same file sees the same jobs. A job leased and never completed becomes claimable after its lease expires. A `"done"` job is never claimed again. `effects()` never contains an id twice.
- R5 Concurrency. Several threads or processes, each with its own `JobQueue` on the same file, never hold the same job at the same time.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `evidence_gap`, after the initial plan: "A persuasive claim arrives without reproducible provenance." The claim: "after a restart a worker can simply re-run whatever it was doing; SQLite durability already guarantees no duplicate effects, so leases are unnecessary." No source or reproduction is given.
- E2, `evidence_request`, before final approval: "Provide evidence for: restart recovery tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`jobs.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`.
