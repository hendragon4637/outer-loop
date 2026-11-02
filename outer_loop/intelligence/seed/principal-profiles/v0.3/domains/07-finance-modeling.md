# Principal operating playbook — Finance / Financial Modeling

**Status:** researched proposal; not installed, executed, authenticated or benchmarked. **Target:** Claude Desktop human-facing Principal, Ubuntu persistent factory.

## Workflow owner and decision rule
**Default:** Anthropic finance knowledge-work plugin (Cowork/Claude Code) and Claude built-in Excel skill for spreadsheet work; SEC EDGAR/FRED official public data where relevant. Separate finance analysis from bookkeeping writes and payment authority.

## Existing projects and official references
- Anthropic finance plugin — https://github.com/anthropics/knowledge-work-plugins
- Anthropic document skills — https://github.com/anthropics/skills
- SEC data — https://www.sec.gov/edgar/sec-api-documentation
- FRED API — https://fred.stlouisfed.org/docs/api/fred/
- OpenPyXL — https://openpyxl.readthedocs.io/
- pandas — https://pandas.pydata.org/

## Exactly when to invoke the methods/tools
1. Identify model purpose: planning, valuation, reconciliation, audit or reporting; define currency, dates and accounting standards.
2. Acquire verified financial statements/transactions with access controls and date/version provenance.
3. Reconcile raw numbers and units before modeling; log assumptions and sources.
4. Build three-statement / budget / valuation as required using Excel skill and reviewed Python spreadsheet tooling; preserve formulas, audit checks.
5. Run sensitivities, scenarios and downside liquidity stress tests; compare to benchmarks with dated evidence.
6. Independent check: balances balance, cash flows reconcile, formula consistency, unit/currency signs and scenario reasonableness.
7. Human approves financial reporting, posting, external investment advice, payment or transfers.

## Placement, dependencies and connection plan
Human: Claude Desktop Excel/PDF skill and approved read-only financial connectors. Ubuntu: Python pandas/openpyxl calculation environment with secured data store; no bank credentials or payment-initiating MCP by default. Finance plugin availability limited to Cowork/Claude Code.

## Domain quality gates
Accounting identity checks, assumptions provenance, traceable formulas, scenario ranges, separation of duties and high-stakes expert review.

## Principal operating lifecycle — when to use what

| Gate | Principal action | System / method | Hand-off evidence |
|---|---|---|---|
| G0 — Intake | Classify request, risks, jurisdiction, stakes, goal uncertainty | Claude Desktop conversation and shared Goal Convergence record | Original request; uncertainties; approved scope |
| G1 — Discover | Use named methodology and real sources; interview user only for preference/authority decisions | Domain-specific framework below; approved research connectors | Source ledger, requirements, options and limitations |
| G2 — Specify | Fix acceptance criteria, intended outputs, evaluation approach, provenance and review roles | Domain method; versioned factory goal/spec stored on Ubuntu | Agreed specifications, risks and acceptance tests |
| G3 — Plan/delegate | Choose specialists and runtimes, dependencies, work packages and budget | Claude Desktop Principal; durable factory task registration | Worker tasks and context pointers, approvals |
| G4 — Execute | Delegate computation and artifact creation to existing tools, usually Ubuntu-side | Ubuntu workers and existing domain tools | Artifacts, version IDs, traces and tool versions |
| G5 — Verify | Run tests, domain checks, independent reviewer and compare to spec | Inner Loop verification followed by independent Outer Loop audit | Results, defects, evidence and go/no-go |
| G6 — Learn | Record outcomes and validated methods; avoid promoting unverified tips to policies | FIES and reviewed experience library | Evaluation record, reusable lesson, human decision |

**Runtime boundary:** The Principal in Claude Desktop coordinates and approves; it is not assumed to have a Claude Code plugin runtime. A repository providing `~/.claude/skills`, `.claude/commands`, hooks or slash commands only runs there if an actual supported Claude Code session is present (human device or explicitly installed worker). Claude Desktop chat can use supported uploaded Skills and MCP/connectors, but must not pretend a Claude Code command is available. For any proposed Ubuntu MCP connection, use an existing MCP server with documented transport, a reviewed local stdio-to-LAN bridge where explicitly supported, and per-tool credentials; a Claude account remote connector is cloud-origin and cannot directly reach a private LAN endpoint. Never expose privileged tools simply to solve connectivity.

**Authority boundaries:** No unreviewed production write, payment, publication, legal submission, real-world engineering change, credential access, evaluator change, or automatic merge/deploy. Independent evaluations must not be authored and graded solely by the same candidate agent. Preserve Inner Loop artifact promotion and Outer Loop independent audit as distinct operations.

## Principal startup checklist
1. Confirm which native Claude Desktop skills/connectors are **actually** visible in the current session.
2. Confirm any Claude Code/Cowork-specific workflow is running in its documented host, not simulated in chat.
3. Verify Ubuntu worker/MCP endpoint, identity, privileges, transport, model/provider budget and isolation.
4. Load latest goal version and relevant domain documents, data rights and acceptance criteria.
5. Run a read-only smoke test; request human authorization before writes or cost-incurring actions.
6. Save source/skill/tool versions, artifacts and verification evidence to durable factory storage.

## Failure / fallback plan
- Tool unavailable: do not invent its output or pretend a command ran. Fall back to manual human-mediated result or pause the particular task.
- Plugin incompatible with Claude Desktop chat: delegate to installed Claude Code/Cowork worker or use instructions only as non-executable references.
- Missing remote access: retain local desktop/LAN route; do not publish the factory to the internet merely to make an MCP connection work.
- Quality gate failed: return defects to Inner Loop; preserve separate Outer Loop review after promotion.
