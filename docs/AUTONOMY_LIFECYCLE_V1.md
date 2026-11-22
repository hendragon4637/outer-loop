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

## Owner authorization (persistent workflow)
Use `outer_loop/OWNER_APPROVAL_WORKFLOW.md`: one-time `enroll` on the Owner workstation, then one `approve` command per project. The manual
keygen/sign steps below are the underlying primitives and for smoke/test use only.

## Owner one-time setup (manual primitives)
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

### Executor isolation (v1.3, `OUTER_LOOP_EXECUTOR_SANDBOX=1`)
`claude -p` runs inside bubblewrap (`executor_sandbox_v1`): private PID namespace (the worker's `/proc/<pid>/environ` is invisible),
`--clearenv`, tmpfs root and HOME. Mounted: system dirs and node/claude read-only; the Executor's OWN Claude credential file; the single
run worktree and its project `.git` read-write (with `.git/hooks` and `.git/config` read-only). NOT mounted: the repo checkout and `.env`
(MCP bearer/reviewer tokens), base_dir (other projects, ledger, jobstore, evidence), `~/.ssh`, `~/.outer-loop*`, approval dirs, systemd
config, Plannotator, and the user's `~/.claude.json` / settings / hooks (which carried a root-capable shell MCP). The autonomy daemon refuses
to advance anything (`EXECUTOR_NOT_ISOLATED`) unless the flag is set. Verified by real-bwrap fixture tests (forbidden + permitted operations).

Residual risk for the pilot: (1) the network is shared (the API needs it), so loopback services stay reachable, but every privileged one needs a
bearer the Executor cannot read; unauthenticated local services (e.g. Plannotator's inbox API) remain reachable; (2) the Executor's own Claude
credential is readable by it (unavoidable) and could be exfiltrated over the network; (3) the project `.git` is writable, so refs of THAT project can be
rewritten (merge scope is re-derived from the recorded run base SHA, not branch names). A separate uid or network namespace with an API-only egress
would close (1)-(3) and is deliberately not built here.

## Executor verdicts (v1.2) and `/goal` interface
Verified on the installed Claude Code (2.1.325 `claude.exe`): `/goal <condition>` takes INLINE text only (hard cap 4000 chars, rejected beyond it);
there is no file/`@path` argument. The delegation therefore keeps the inline `/goal` and ships the long task via `--append-system-prompt-file`
(already the case). Only the condition's wording changed; the approved goal and frozen criteria are untouched.

Verdict = trusted facts, not the Executor's word (`executor_vnext.assess`): real worktree HEAD, clean tracked tree, harness-run `make test` on the
committed HEAD (strict bwrap), denial classification, BMAD steps. A self-reported BLOCKED whose trusted evidence verifies is reconciled to a pass
(recorded, `reconciled=true`); blocking denials (credential reads, protected-path writes, denied project edits) stay blocked.
Typed failures and what the daemon does: `IMPLEMENTATION_FAILED`/`EVIDENCE_MISSING` -> bounded continuation; `REPORTING_FAILURE` -> tiny report-only
continuation (<=12 turns); `PERMISSION_REQUIRED`/`RESOURCE_LIMIT` -> escalate once, no retry. Dry-run any finished job:
`python -c "from outer_loop import executor_vnext as e; print(e.reassess_from_evidence('<base>', '<job_id>'))"` (read-only).
