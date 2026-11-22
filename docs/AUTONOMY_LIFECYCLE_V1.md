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
