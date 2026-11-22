# Autonomy lifecycle v1 (flags OFF by default)

**Trust model.** The owner signs a policy offline (Ed25519). The device holds only the public key.
The policy authorizes a *class of work* (project, frozen-criteria hash, allowed paths, frozen files,
per-criterion check commands, budget, expiry <= 30 days). It never names a commit.
The exact SHA is verified afterwards by the deterministic acceptance gate (bwrap, no network) and
pinned in the ledger; only that SHA's branch tip is merged.

| Tier | Review requirement | Merge |
|---|---|---|
| experimental | n/a | never |
| autonomous_low_risk | deterministic gate PASS for the exact SHA (receipt `review_kind=deterministic_gate`, **not** independent human/model review) | automatic |
| protected | authenticated independent reviewer (MCP `factory-reviewer` token); gate identity rejected; FR-001 still applies | after review |

Internal Builder/Tester/Reviewer receipts (`role_receipts_v1`) are Executor evidence only.

## Owner one-time setup (on the owner's machine)
```bash
python -m outer_loop.autonomy_owner_v1 keygen --out-dir ~/.outer-loop-owner      # keep owner.key private
python examples/autonomy-smoke-v1/make_policy.py --days 7 --out-dir ./approval   # review policy.unsigned.json
python -m outer_loop.autonomy_owner_v1 sign --key ~/.outer-loop-owner/owner.key \
    --policy approval/policy.unsigned.json --out approval/policy.signed.json
```
Copy only `owner.pub` and `policy.signed.json` to the device.

## Device activation (disposable project only)
Worker drop-in (`systemctl --user edit outer-loop-worker`):
```
Environment=OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE=/path/owner.pub
Environment=OUTER_LOOP_AUTONOMY_POLICY_FILE=/path/policy.signed.json
Environment=OUTER_LOOP_AUTONOMY_CONTROLLER_V1=1
Environment=OUTER_LOOP_AUTONOMY_MERGE_POLICY_REQUIRED=1
```
Rollback: remove the four lines and restart the worker. Ledger/gate records live in `<base>/.autonomy/`.

## Known limits
- Executor-authored `.outer_loop/` metadata on the run branch is not builder-scope checked.
- A denied promote ends the run as `escalated` (`merge_policy_denied`); recovery is a new run.
- Repair requests are returned to the caller; enqueueing the next Executor job stays a Principal/MCP action.

## Unattended operation (daemon) — v1.1
Delegation is the ONLY manual step: the Principal enqueues one Executor job (`executor_vnext_enqueue`, or a registered
Plannotator task thread). Everything after is `outer_loop.autonomy_daemon_v1 --once`, run by `outer-loop-autonomy.timer`:

1. Executor job done with a machine-checked `OUTER_LOOP_REPORT` (COMPLETE, head_sha == real worktree HEAD, clean tree, tests OK;
   `OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT=1`). Anything else -> bounded automatic continuation (new run_id, re-issued goal contract).
2. Exact-runtime preflight; role receipts (union over the chain's sessions); headless BMAD methodology receipt
   (playbook `bmad-headless-code-review` bound + report steps + >= 3 real completed read-only subagents in the event log).
3. Handoff through the loopback HTTP MCP service (`outer-loop-mcp-http.service`): the **bearer token** yields `factory-builder`.
4. Deterministic gate on the exact SHA (bwrap) -> policy-authorized merge of that SHA. Gate FAIL -> fresh run-N + bounded repair job.
5. Budget (`max_repair_attempts`) exhausted, bad/missing policy, failed preflight, evidence mismatch -> durable ESCALATE/BLOCKED + Plannotator notice. Never a merge.

Crash/replay safety: ledger claims (attempt row claimed before enqueue; orphan attempts recovered once), handoff reply loss reconciled
from the checkpoint, transport errors retried at most 5 times, evidence manifest hash pinned in the job row.

### Residual risk (owner decision needed)
The Executor (`claude -p`) runs as the same OS user as the token holders and is not itself sandboxed. Mitigations: secret-scrubbed child
environment, `--disallowedTools Read(...)` for `.env`/keys/approvals, narrow Bash allowlist. A determined Executor running arbitrary code via
`make test` could still read same-uid files. Impact is bounded because merge authority is the independent gate + signed policy, not the
Executor's receipts, but real isolation needs a dedicated uid or running the Executor under bwrap.
