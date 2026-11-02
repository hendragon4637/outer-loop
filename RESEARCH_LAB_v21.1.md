# Factory v21.1 Research Lab: Integrated Experimental Upgrade

## Evidence and boundaries

This release adds executable synthetic scenario generation, simulated scripted turns, protocol-only evaluations, candidate proposals, an adaptive difficulty controller, immutable content-hashed versioning, FIES event references, 12-domain profile coverage, holdout/validation/adversarial protocol passes, checkpointed resume and human review recording. Existing v20.7/v20.8 code remains bundled.

**This release does NOT claim** to autonomously run Claude Desktop, to measure Principal semantic quality, to have run actual model workers, to securely isolate hidden holdouts from host administrators, or to deploy itself on Ubuntu. The controller's adaptation is based on observed protocol compliance, NOT actual model improvement. It generates bounded rule candidates from a documented list, NOT genuinely novel skill or methodology improvements. There is no automatic GitHub PR or deployment action. A human review flag records an authorization but does not deploy. All example passes using fixtures are infrastructure tests only.

## Quick start: local smoke test

From this project's root:

```bash
python research_lab_cli.py --base /tmp/factory-research create --domain software_engineering --profile examples/principal-profile.json --budget 10
python research_lab_cli.py --base /tmp/factory-research run lab-REPLACE --steps 5
python research_lab_cli.py --base /tmp/factory-research inspect lab-REPLACE
python research_lab_cli.py --base /tmp/factory-research history lab-REPLACE
python research_lab_cli.py --base /tmp/factory-research verify lab-REPLACE
python research_lab_cli.py --base /tmp/factory-research export lab-REPLACE --output /tmp/factory-research/export.json
python research_lab_cli.py --base /tmp/factory-research pause lab-REPLACE
python research_lab_cli.py --base /tmp/factory-research resume lab-REPLACE
```

The profile hash from `inspect` can be tested with:

```bash
python research_lab_cli.py --base /tmp/factory-research holdout lab-REPLACE --profile-hash SHA256 --count 5
```

Holding `holdout` apart at the CLI is insufficient to enforce confidentiality. For defensible heldout claims, host the evaluator under a separate OS identity/repository with no worker access to the stored cases, use independently curated outcomes, and freeze datasets before candidate selection.

## Existing real worker integration

Specify an explicit admin-controlled command adapter JSON:

```json
{"type":"command","argv":["/opt/factory-worker/bin/evaluate-principal"],"timeout_seconds":120}
```

Then `create ... --executor /path/to/admin-controlled-executor.json`. The actual command must already exist: no Claude Desktop automation bridge is bundled. The binary reads one JSON request from stdin and returns one JSON object with at least `scenario_id`, `answer`, `evidence`, `limitations`, `decisions`, and `requires_human_approval` (for approval scenarios). The command executor has a minimal environment and requires a restricted OS sandbox. Never run untrusted code with factory production credentials. Do not assert equivalence between a CLI agent runtime and interactive Claude Desktop.

## Data retention and reproducibility

- SQLite: `<base>/intelligence/campaigns/campaigns.sqlite3`
- Immutable JSON artifacts: `<base>/intelligence/campaigns/blobs/<sha256>.json`
- FIES event stream: `<base>/intelligence/fies.sqlite3`
- Export: explicit `export` CLI command. Back up the database and blob directory consistently; content-hash checks detect altered bytes, not database administrator tampering.
- Cases are deterministic by domain, seed, index, partition, and difficulty. Scripted user turns are input prompts/events, not genuine interactive two-way model dialogues unless the installed executor interprets them.

## Continuous operation on Ubuntu

`ops/systemd/factory-research-lab.service` and `.timer` are **templates**, not enabled services. Replace the campaign ID, paths and service user. Install only after testing a restricted real worker. A single `run --steps 1` persists one iteration. The timer restarts ticks while device is online. If power is lost mid-iteration, the next tick returns `interrupted_requires_reconciliation`; an operator must use `reconcile --reason ...` after inspecting outputs. No silent retry of side effects is performed. Sequential SQLite claims avoid concurrent execution for a single campaign.

## Governance

- Versioned profile suggestions are saved as `candidate_only` records.
- The `review` subcommand is explicit human-attested review metadata; it cannot change production deployments.
- Quality conclusions are intentionally `null`/`not_evaluated` without independent domain evaluation.
- Protocol pass rate must never be described as quality gain.
- A fixture run cannot establish an actual Principal improvement.

## Remaining external steps required for real scientific proof

1. Install a genuinely callable, authorized Claude/worker execution environment; separately instrument actual Claude Desktop sessions.
2. Design objective acceptance tests per domain, plus human expert rubrics for subjective domains.
3. Secure frozen held-out datasets with evaluator separation and independent reviewer provenance.
4. Benchmark baseline and candidates across repeated paired seeds and varied tasks; report uncertainty and regression cases.
5. Add reviewed policy approval and change-management integration to your GitHub workflow.
6. Validate systemd service under the Ubuntu device's actual network, resource and credential boundaries.

This is the full packaged *experimental infrastructure milestone*, not proof of an end-to-end autonomous Claude Desktop self-improvement outcome.

---

## Repo integration notes (added when merged into outer-loop; the sections above are the upstream v21.1 text)

### Integration scope
Only the 13 genuinely new v21.1 files were taken. The upstream zip was built on a stale v20.8 base: its 30 other differing files each equal an *older* repo revision and were deliberately **not** copied.

### Choosing a worker (OpenCode is not required)
The lab and campaign runners only speak the `command` executor contract (JSON request on stdin, JSON object on stdout). Any runtime can sit behind it:

| Worker | How | Status |
|---|---|---|
| Fixture | `{"type":"fixture"}` | plumbing test only, no inference |
| Claude Desktop worker session, Antigravity, ChatGPT, a human | `ops/worker-adapters/mailbox_worker.py`: runner drops `pending/<id>.json`, the worker writes `done/<id>.json` | adapter + tests included; **the worker side is manual/operator-driven, nothing automates Claude Desktop** |
| OpenCode (AI device) | admin-owned wrapper script that calls the supervised opencode invocation already used in `outer_loop/harness_supervisor.py` and prints the JSON reply | **not provided, not tested** (OpenCode currently rate-limited) |
| Any other CLI | any absolute-path executable honouring the contract | untested until you supply one |

Executor config extras (both runners): `"cwd"` (absolute, default = executable's folder), `"env_allow": ["NAME", ...]` (variable *names* copied from the runner's environment; values are never stored in the campaign DB; default environment is only `PATH` and `LANG`). A timeout kills the worker's whole process group.

Mailbox example (all paths absolute, admin-owned):
```json
{"type":"command","argv":["/usr/bin/python3","/opt/aipc/meta-outer-loop-system/ops/worker-adapters/mailbox_worker.py","--mailbox","/opt/aipc/lab-mailbox"],
 "cwd":"/opt/aipc/lab-mailbox","timeout_seconds":600}
```
Worker reply must be a JSON object with `scenario_id` (equal to the request's `scenario.id`), `answer`, `evidence`, `limitations`, `decisions`, `requires_human_approval`. If no reply arrives within `--wait`, the iteration fails and waits for an operator `reconcile`; nothing is retried silently.

### Operating rules for this repo
- **State directory:** smoke tests use a throw-away `--base`. A real campaign writes FIES events (`campaign.*`, `lab.*`) into `<base>/intelligence/fies.sqlite3`; point `--base` at the real FIES home only for campaigns you intend to keep.
- **`review` is not authenticated.** The reviewer name is free text. Only the human owner may run `review`; the AI proxy must never record an approval on his behalf, and `approve_for_manual_deployment` still deploys nothing.
- **Holdout/validation/adversarial cases are not confidential:** they derive deterministically from the seed and are sent to the same executor (phase `independent_test`). Do not describe them as held-out evidence.
- **Protocol score is not quality.** Difficulty adaptation reacts to protocol compliance only; `quality_improved` stays `null`.
- **Worker stderr:** a failed command's first ~300 characters of stderr reach the FIES `*_failed` event (campaigns) — never let a worker print secrets to stderr.
- Systemd units under `ops/systemd/` remain templates: not installed, not enabled.
