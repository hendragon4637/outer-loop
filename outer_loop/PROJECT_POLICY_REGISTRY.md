# Project-scoped autonomous policy activation and review regression proposals

## Migration: one-time service configuration (AI device)

Existing runtime uses a single `OUTER_LOOP_AUTONOMY_POLICY_FILE` in per-project
systemd drop-ins; that causes project switching and worker restarts.

The merged code adds an opt-in `OUTER_LOOP_AUTONOMY_POLICY_DIR` interpreted
by **both** the timer-driven `autonomy_daemon_v1` and the worker's
`autonomy_controller_v1.require_merge_policy`. Set the same absolute
directory path on both processes *once*, for example:

```ini
[Service]
Environment=OUTER_LOOP_AUTONOMY_POLICY_DIR=/home/aipc/outer-loop-approval
```

The folder layout is the existing Mac Owner utility's output:

```text
/home/aipc/outer-loop-approval/
  inv-001-inventory-reservation/policy.signed.json
  next-project/policy.signed.json
```

**Do not create policy files yourself.** The standalone Mac tool uploads the
Owner-signed envelope into the pre-created project folder. The server loads and
verifies it **afresh for each project on each invocation**: exact project ID,
Ed25519 signature against the configured Owner public key, schema, policy shape,
expiry, signed criteria hash, paths and budget. A project's expired or tampered
policy cannot authorize another project. Project IDs are strictly validated and
symlinks are refused. No private key leaves the Mac.

One-time operational migration:

1. Snapshot the current user-service unit, drop-in and policy configuration.
   Inspect actual unit names and `EnvironmentFiles` before edits. Ensure no
   Executor/merge transaction is active.
2. Configure a **single durable** drop-in/environment setting on **both** the
   worker and autonomy daemon. Keep other security and MCP configuration intact.
3. Remove *only* the old sample-specific policy-file environment overrides
   (such as `80-autonomy-orders.conf` and `85-autonomy-inv001.conf`) **after**
   the directory setting is verified. Do not delete policy evidence or ledgers.
4. Reload user systemd and restart affected services **once**, in a safe idle
   window, then confirm they both see the same `POLICY_DIR`. Keep the timer
   disabled unless a newly authorized project actually needs autonomous progress.
5. Perform a no-paid-run integration check with two distinct signed, mocked/test
   policies, plus negative wrong-project/expired/missing-key/unsigned cases.
   Never forge a production Owner signature or promote an existing sample.
6. On future projects, the Principal prepares the project folder; the Owner
   approves using `python3 ~/owner_approve.py approve --project ... --sha256 ...`.
   The existing worker and daemon discover the signed policy without changing
   systemd files or restarting processes.

`OUTER_LOOP_AUTONOMY_POLICY_FILE` retains legacy behavior when
`OUTER_LOOP_AUTONOMY_POLICY_DIR` is unset. When the directory is set, it **never**
falls back to the stale legacy file.

This change does **not** turn the timer on or expand authority. The signed
policy's `max_runs` and `max_repair_attempts` still cap execution.
The deterministic exact-SHA merge gate remains intact.

## Internal review → regression proposals (not automatic tests)

`review_regression_candidates_v1.py` records a bounded, immutable candidate
against **existing Executor evidence**, with its SHA-256 and the reviewed commit
SHA, without changing the product, running a model, or promoting playbooks.

Example after inspecting the actual review event evidence:

```sh
python -m outer_loop.review_regression_candidates_v1 \
  --base /path/to/factory-base \
  --project inv-001-inventory-reservation --run run-1 \
  --sha <actual-40-to-64-character-reviewed-commit> \
  --evidence raw/claude-events.jsonl \
  --code RESERVATION_ID_OVERFLOW \
  --summary "Internal reviewer found an OverflowError on a huge reservation ID." \
  --proposed-test "Add a boundary regression test that large reservation IDs return validation errors."
```

Evidence source must be an existing regular file under
`<base>/executor-evidence/<project>/<run>`; outside paths and symlinks are
blocked. The resulting record is stored privately under
`<base>/.autonomy/review-regression-candidates/<project>/<sha256>.json`.
Exact replays deduplicate; contradictory claims for the same immutable source
identity fail.

The record explicitly states **internal_untrusted**,
`independent_review_verified=false`, `regression_test_created=false`,
`auto_promotion=false`. Later, independently authenticated reviewers may
verify and attach a grounded finding through the **existing**
`learning_evidence.attach_findings`/FIES machinery, preserving its eligibility
and approval restrictions. This command itself is **not** that review and
does not create production tests. Use it only for findings actually supported
by the referenced evidence; don't fabricate an independent judgment.

Tests:

```sh
python -m pytest -q tests/test_project_policy_and_review_regressions_v1.py \
  tests/test_autonomy_daemon_v1.py tests/test_autonomy_controller_v1.py \
  tests/test_real_project_learning.py
```
