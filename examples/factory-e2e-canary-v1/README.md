# Factory E2E Canary v1 (real AI-device smoke project)

This is a **disposable, ultra-small project** designed to prove the actual
Owner-signed Principal → canonical dispatch → real Claude Code → methodology
receipt → authenticated HTTP MCP handoff → deterministic gate → authorized
low-risk merge lifecycle on the AI device.

* Initial `make test` intentionally **fails** until Claude implements the
  one `normalize_tags` function. Three deterministic unit tests should take
  well under a second (runtime startup not included).
* Native Claude methodology; **no BMAD playbook required**. Real Builder,
  Tester and Internal Reviewer subagents and structured Executor evidence are
  still required. This is not a way to bypass proof or independent review.
* `make_policy.py --out-dir ...` prepares an **unsigned** 1-day,
  project-scoped low-risk policy with max_runs=1, max_repair_attempts=1.
  It **does not sign**. The enrolled Owner on Mac must sign using the existing
  `~/owner_approve.py` flow after inspecting the SHA and scope.
* Seed a brand-new `factory-canary-001` factory project from these files
  using the existing project registration + task spec + graph-run workflow.
  Do not edit the original example or any production project.
* Bind the signed manifest and project-specific policy, call canonical
  dispatch `--check` then `--enqueue` exactly once, and observe the daemon.
* A low-risk gate PASS tests deterministic acceptance only. Independently
  validate the protected-tier reviewer *denial* in isolated integration
  tests; do not claim a live protected-tier review was exercised here.
* **STOP** on any policy, credential, worker, role, or receipt mismatch;
  do not add overrides, re-sign automatically, or spend repair budget
  trying to fix factory faults.

Record SHA, job ID, evidence manifest/hash, methodology receipt, role evidence,
authenticated handoff, actual acceptance result, merge authorization, and
Plannotator thread URL before declaring E2E PASS.
