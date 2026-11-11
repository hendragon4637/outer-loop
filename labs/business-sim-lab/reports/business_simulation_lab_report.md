# Business Simulation Laboratory Report

Generated: 2026-11-11 (Asia/Jakarta)

## 1. Executive verdict

**COMPLETE for the approved no-LLM scope.** A standalone, reproducible laboratory is operational at `/home/aipc/business-sim-lab`.

- Prosus Vending Bench: installed from a pinned commit; provider-free scripted baseline ran twice with identical output.
- Mesa: pinned package installed; an official-style Boltzmann wealth model and a minimal synthetic market ran twice deterministically.
- SimPy: pinned package installed; two factory-capacity policies ran twice deterministically.
- Microsoft Magentic Marketplace: pinned source and package installed; provider-free protocol/SQLite-capable components passed upstream tests and a deterministic lexical-discovery interaction. Full LLM negotiation was intentionally not run.
- ERPNext: feasibility completed; no deployment, with a no-go-now recommendation.
- Shared neutral schema, scripts, hashes, rollback instructions and Principal handoff are complete.

This laboratory does not control the factory and is not registered as an MCP server. It does not write production FIES. Claude Desktop remains integration authority.

## 2. Non-interference evidence

Protected resources were treated as hard exclusions:

- Claude-owned AQ-007 directories observed read-only: `/home/aipc/aq007run` and `/home/aipc/aq007seal`.
- No AQ-007 process was started, stopped, signaled or inspected beyond process/path metadata.
- No AQ-007 branch was checked out, modified, reset, rebased, pushed or scored.
- Production checkout `/opt/aipc/meta-outer-loop-system` was read only.
- Production FIES was not opened for write and received no lab records.
- Shared Xvfb display `:98` remained running under its existing PID and was never used, reset or restarted.
- No factory, portal, orchestration, Docker, network or user-manager service was restarted.
- No Claude MCP or scheduled-task configuration was changed.
- No production credential was passed to a simulator. Marketplace tests ran under `env -i`.
- No OpenCode, Promptfoo, paid model API or local inference was used.
- GPU use was disabled by policy and not requested.
- Swap remained zero.

Preflight showed approximately 16 GiB available RAM, 417 GiB free disk, load below 1, and no active AQ-007 workload. The lab footprint at verification was about 432 MB, below the 8 GiB ceiling.

## 3. Pinned tools and licenses

| Tool | Pin | License | Actual test level |
|---|---|---|---|
| Prosus Vending Bench | `f9a1d7efde193de2242ed5afb1f3a326e362c75d` | Apache-2.0 | Provider-free scripted reference baseline |
| Mesa | `3.3.0` | Apache-2.0 | Official-style wealth model + minimal custom market |
| SimPy | `4.1.1` | MIT | Minimal factory-capacity model, two policies |
| Magentic Marketplace | `9a651c7632685e4aeb2956dfe315df0cec6e8a92`, package 0.1.0 | MIT | Provider-free protocol tests and lexical discovery |
| ERPNext | inspected `c73022a517c6dfb8858fc2cd6bc95e542aa51723` | GPL-3.0 | Feasibility only |
| frappe_docker | inspected `adb65c3e6bea083095bb88dc45f589ab37ead072` | MIT | Static deployment feasibility only |

All Python dependencies live in separate lab virtual environments. System Python and factory virtual environments were not modified. Exact freeze files are under `manifests/`.

## 4. Vending Bench

Upstream explicitly provides a no-dependency, no-model reference operator.

Command behavior:

- Seed: 1
- Horizon: 30 simulated days
- Machines: 6 across 3 locations
- Tool calls: 506
- Units sold: 998
- Gross simulated revenue: EUR 3,082.96
- Spot fees reported: EUR 360.00
- Final balance: EUR 3,302.96
- Net worth: EUR 3,304.62
- Profit relative to EUR 1,500 starting balance: EUR 1,804.62
- Reputation: 0.88
- Repeated output SHA-256: `c0a36f809997c2b81f55d47389fc9107f27c1c9a7219ad3357636184c9c78964`
- Deterministic repeat: yes
- Measured wall time: 0.08s
- Measured peak RSS: 19,052 KiB

The result is a privileged scripted calibration reference, not model performance. Total costs are not emitted as one authoritative field, so the shared result reports simulated costs as missing rather than inventing them.

The MCP simulation interface was inspected but no model client was attached.

## 5. Mesa

Installed Mesa 3.3.0.

Two provider-free pieces were exercised:

1. Official-style Boltzmann wealth exchange model with seeded Mesa agents.
2. Minimal two-provider synthetic service market with 40 customers and 12 periods.

Seed 17 results:

- Value provider: 263 sales, simulated revenue 1,841
- Premium provider: 51 sales, simulated revenue 561
- Combined simulated revenue: 2,402
- Deterministic repeat after excluding elapsed-time metadata: yes
- Measured wall time: 0.49s
- Measured peak RSS: 97,184 KiB

Costs and profit were not modeled, so those schema fields are null.

## 6. SimPy

Installed SimPy 4.1.1.

The model simulates only synthetic factory workload; it does not submit real jobs.

Seed 23, two policies:

| Policy | Arrived | Completed | Rejected | Mean wait | Max wait | Slot utilization | Budget units |
|---|---:|---:|---:|---:|---:|---:|---:|
| Conservative, 1 slot | 25 | 22 | 0 | 39.0393 | 76.1663 | 0.8994 | 156.7016 |
| Throughput, 2 slots | 25 | 25 | 0 | 4.3248 | 12.1591 | 0.5305 | 185.1206 |

- Deterministic repeat after excluding elapsed-time metadata: yes
- Measured wall time: 0.04s
- Measured peak RSS: 20,212 KiB
- JSON and CSV were exported.

The comparison illustrates queue/resource tradeoffs only; it is not a production scheduling recommendation.

## 7. Magentic Marketplace

The upstream package requires Python 3.11+ and installs clients for Anthropic, OpenAI, Gemini and Azure, but no provider was configured or invoked.

Provider-free qualification:

- CLI discovery succeeded.
- 139 selected upstream protocol/platform cases were collected.
- 95 passed.
- 44 were skipped by upstream parameterization.
- 12 provider/PostgreSQL/RnR cases were explicitly deselected.
- Tests ran with an empty environment, without API keys.
- A real supported lexical ranking interaction ran twice with identical results:
  - bakery query ranked bakery first
  - sushi query ranked sushi first
  - Wi-Fi/coffee query ranked cafe first
- Measured wall time: 0.25s
- Measured peak RSS: 59,400 KiB

Not claimed:

- No live LLM buyer or seller.
- No negotiation/proposal generation by a model.
- No PostgreSQL or pgAdmin service.
- No UI.
- No payment or real transaction.
- No RnR embedding/torch extra.

The upstream Compose file would publish PostgreSQL on host 5432 and pgAdmin on 8080, both conflicting with existing device services. It was not started. SQLite-capable code and supported protocol tests provide the safe infrastructure-level qualification.

## 8. Shared result schema

Schema: `schemas/simulation-result.schema.json`.

Required neutral fields:

- simulator ID and version
- scenario ID and seed
- start and end state
- simulated revenue
- simulated costs
- simulated profit/loss
- resource utilization
- success/failure/partial/blocked status
- execution time
- limitations
- optional evidence paths and hashes

Missing economic fields are explicitly null. Results are consolidated in `results/consolidated-results.json` with a warning that unrelated economic values must not be combined into a composite score.

Potential factory-facing operations, designed but not registered:

- `list_simulations`
- `run_bounded_simulation`
- `query_simulation_result`
- `export_simulation_evidence`
- `stop_simulation_job`

These should be a thin deterministic CLI/MCP adapter over the existing scripts, not another orchestrator.

## 9. Resource and security controls

Every measured simulator run was sequential and wrapped by a transient user scope with:

- `MemoryMax=3G`
- `MemorySwapMax=0`
- `CPUQuota=200%`
- `TasksMax=128`
- `NoNewPrivileges=yes`
- bounded runtime

No background loop or persistent lab service exists. No unexpected listener was created. No lab scope remained after tests.

The one-command smoke suite verifies:

- zero swap
- lab disk below 8 GiB
- at least 3 GiB available RAM
- exact vendor commits
- required result fields
- no protected-path symlink
- no prohibited model/executor process
- no lingering lab scope

## 10. Reproducibility

Primary commands:

```bash
/home/aipc/business-sim-lab/scripts/install.sh
/home/aipc/business-sim-lab/scripts/smoke-all.sh
/home/aipc/business-sim-lab/scripts/verify.sh
/home/aipc/business-sim-lab/scripts/export-evidence.sh
```

Installation is pinned to two Git commits and exact top-level package versions. Freeze files record transitive package resolution.

The smoke suite completed successfully after installation. Seeded comparisons were identical after excluding runtime-duration metadata.

## 11. ERPNext feasibility

Verdict: **do not install now**.

Official deployment requires a multi-service durable stack: application backend/frontend, WebSocket, queue workers, scheduler, MariaDB, cache/queue stores, site data and backups. The existing device already carries multiple databases and business applications.

ERPNext is suitable later for accounting, invoicing, purchasing, inventory and project tracking. Frappe provides authenticated REST/RPC access under `/api/resource`, `/api/method` and v15 `/api/v1`.

Revisit only when:

- a real customer/project needs business records;
- the owner approves persistent services and credential/retention policy;
- capacity is reassessed;
- a disposable pilot proves backup/restore and API mapping.

Full rationale: `reports/erpnext_feasibility.md`.

## 12. Adoption order

1. SimPy — lowest operational cost; use for bounded capacity what-if analysis.
2. Mesa — use for minimal seeded market/demand experiments.
3. Vending Bench — use as a long-horizon business-decision benchmark with its economy/version clearly pinned.
4. Magentic Marketplace provider-free protocol — use for discovery/schema experiments; wait for explicit paid-provider or approved remote-model policy before full agent simulation.
5. ERPNext — defer until an actual operational accounting/project need exists.

## 13. Proposed Principal workflow

1. Claude defines a business hypothesis and chooses one simulator.
2. Freeze scenario, seed, tool version, limits and success criteria.
3. Run one bounded simulation through `smoke-all.sh` patterns or a simulator-specific command.
4. Validate the neutral schema and evidence hashes.
5. Review limitations; never compare unrelated monetary fields as a universal score.
6. If experimental FIES capture is desired, Claude registers only the result and hashes after human/Principal review. The lab itself remains FIES-read/write disconnected.
7. Promote no configuration into production without owner approval and independent review where required.

Scheduling strategy:

- one simulator at a time;
- interactive/on-demand, not cron;
- 2 CPU / 3 GiB / zero-swap limits;
- stop after a bounded run;
- prefer low-cost SimPy/Mesa first;
- never overlap with AQ acceptance runs.

## 14. Rollback and uninstall

No production rollback is required because production was not changed.

To stop a lab process:

```bash
/home/aipc/business-sim-lab/scripts/stop-all.sh
```

To uninstall after evidence preservation, owner may archive the report and hashes, then remove only `/home/aipc/business-sim-lab`. Do not run cleanup against a parent directory, AQ paths, factory worktrees or shared environments.

No containers, system services, firewall rules, databases or boot entries were created.

## 15. Limitations and blockers

- Full Magentic Marketplace simulation is blocked by live model-provider requirements and was not fabricated.
- Marketplace PostgreSQL compose was not started due existing port conflicts and unnecessary durable state.
- Vending Bench’s model-run path was not used; only the official provider-free scripted reference.
- Mesa market and SimPy workload are deliberately small synthetic examples.
- ERPNext was not deployed by design.
- Actual Claude Desktop invocation of a future lab adapter remains untested because no MCP registration was authorized.
- Resource caps were enforced; measurements are process peak RSS from `time -v` executed inside each transient scope.

## 16. Claude Desktop integration instructions

See `docs/PRINCIPAL_HANDOFF.md`.

The lab should remain standalone until Claude finishes AQ-007 and explicitly chooses to integrate it. Do not edit the production playbook, Project instructions, MCP configuration or AQ branch as part of handoff.

## 17. Evidence map

- Installation manifest: `manifests/install-manifest.json`
- Dependency freezes: `manifests/*-freeze.txt`
- Canonical results: `results/*-run1.json`
- Consolidated results: `results/consolidated-results.json`
- Raw test/runtime evidence: `evidence/`
- Shared schema: `schemas/simulation-result.schema.json`
- Verification scripts: `scripts/`
- Principal handoff: `docs/PRINCIPAL_HANDOFF.md`
- Evidence hashes: `evidence/SHA256SUMS`
