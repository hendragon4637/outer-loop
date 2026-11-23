# Outer Loop factory E2E integration upgrade v1

## Scope and audit

This release consolidates the previously divergent Principal dispatcher,
Executor methodology receipt, and unattended daemon repair ledgers.

* **Canonical dispatch:** initial `run-N` or a budgeted corrective job
  `run-N-aK` with explicit `target_run_id=run-N`. The target stays the
  existing registered factory worktree, never a new run or arbitrary path.
* **Method:** a single bound BMAD playbook requires every BMAD step and three
  genuinely completed read-only review subagents. With no BMAD primary, native
  Claude `/goal` is an accepted methodology **only** when the real event log
  proves Builder, Tester and Internal Reviewer roles and the structured
  Executor self-PASS report exists. It remains a self-assessment, not a gate.
* **Owner authority:** requires a verified project-specific Ed25519 signed
  policy, a matching `policy:<policy_id>` goal approval binding, correct
  manifest hash, frozen files, run phase, branch, clean worktree and sandbox.
  A corrective run is admitted only after a prior finished self-PASS whose
  original evidence or approval binding cannot complete a valid handoff.
* **Pre-dispatch:** exact caller preflight rejects disabled structured reporting, unsupported/missing playbooks, missing policy, wrong approval or frozen files before consuming Executor tokens. The caller environment must match the actual worker; the live smoke independently checks worker environment.
* **Budget:** daemon and privileged Principal dispatch share a SQLite
  `BEGIN IMMEDIATE` count-and-claim ledger. Attempts across all runs count
  toward the same Owner budget. A claim is durable before enqueue, and its
  immutable request is recovered by the daemon if enqueue is interrupted.
  A rotated signed policy **blocks replay**, never inherits new authority.
* **Trust boundaries:** local aipc shell is privileged but not an authenticated
  MCP actor. The HTTP MCP token/role is enforced separately; the Owner Mac
  retains the private key; protected-tier external review is separate from
  deterministic gate and native/BMAD internal evaluation.

## Known limitations

This upgrade does not assert that the current AI device has a working HTTP MCP
transport or an independently reviewed protected-tier workflow. GitHub Actions
runs isolated graph+jobstore+TEST-key policy tests, with a simulated agent,
MCP handoff injection, and real sandbox tests where Linux user namespaces
permit. They cannot substitute for a signed **live** Owner canary.

The Principal code contract is advisory. Authentication of the privileged
shell actor remains an operational obligation.

No existing PRJ-013 policy, ledger, worktree, or evidence should be changed by
deployment. That project needs separate Owner approval if its repair budget
remains exhausted.

## Offline release verification

```bash
python -m compileall -q outer_loop tests/test_factory_e2e_contract_v1.py
python -m pytest -q \
  tests/test_factory_e2e_contract_v1.py \
  tests/test_principal_approved_dispatch_v1.py \
  tests/test_autonomy_daemon_v1.py \
  tests/test_autonomy_lifecycle_v1.py \
  tests/test_autonomy_controller_v1.py \
  tests/test_project_policy_and_review_regressions_v1.py \
  tests/test_executor_sandbox_v1.py \
  tests/test_vnext_executor_raib.py
```

The CI workflow `.github/workflows/factory-e2e-contract-v1.yml`
also validates generation of the unsigned fast canary policy and deliberately
RED seed tests.

## Live factory canary

Project fixture: `examples/factory-e2e-canary-v1/`, project ID
`factory-canary-001`. Only `canary.py` may be modified by the Executor.

1. Complete a **read-only** AI-device snapshot, report exact deployed SHA,
   flags for each of daemon, worker, authenticated MCP and Principal shell,
   `bwrap` availability, `/proc/swaps`, Owner trust-key fingerprint,
   active work, policy store and Plannotator thread.
2. Deploy by clean-tree fast-forward only after quiescence. Never restart an
   active Executor or change service flags to hide a preflight failure.
3. Re-run the isolated suite on the device in a staging checkout with
   temporary test keys/data. Do not run offline tests against production base.
4. Register a **new isolated factory project** `factory-canary-001`.
   Seed `canary.py`, frozen `tests/test_canary.py`, `Makefile`,
   `AGENTS.md`, and `tests/__init__.py` from this exact fixture. Confirm
   seed tests are RED, create the factory task specification and graph run-1,
   and bind the exact frozen acceptance manifest.
5. Prepare the unsigned Owner policy with
   `python3 examples/factory-e2e-canary-v1/make_policy.py --days 1 --project factory-canary-001 --out-dir <safe-stage-dir>`.
   Validate scope, hashes, paths, expiry, `max_runs=1`,
   `max_repair_attempts=1`. Report the exact canonical policy hash and
   existing Mac approval command. **STOP at OWNER_SIGNATURE_REQUIRED**.
   The Mac must sign on its own private-key workstation; there is no proxy.
6. Once the signature is externally supplied, verify the envelope using the
   pinned Owner public key. Use the existing canonical Principal dispatcher:
   first `--check`, then `--enqueue`, **with playbooks=[]** (native method).
   Bind `goal_contract.approval_ref=policy:factory-canary-001-v1-policy`.
   The Executor should implement only `normalize_tags`.
7. Follow the real worker, real Claude Code /goal, recorded Builder/Tester/
   Reviewer roles, `OUTER_LOOP_REPORT`, evidence manifest, native workflow
   receipt, HTTP MCP authenticated handoff, deterministic acceptance,
   exact-SHA low-risk merge and Plannotator publication.
8. Require a single bounded attempt to reach the authorized terminal state,
   and verify duplicate daemon ticks/dispatch are idempotent. If any factory
   infrastructure check fails, STOP rather than consuming repair budget.
9. Publish a table showing PASS/FAIL/UNVERIFIED for every boundary with log
   references and hash/IDs. Report independent protected-tier review as
   **NOT TESTED LIVE**, never infer it from low-risk canary acceptance.

## Rollback

Save the pre-deployment master SHA. If startup/regression fails, leave
production policies/ledgers alone, do not force reset master, and hand the
owner an exact reversible code-only rollback plan for the deployment window.
