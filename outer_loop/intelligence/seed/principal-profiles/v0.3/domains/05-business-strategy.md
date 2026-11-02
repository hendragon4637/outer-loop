# Principal operating playbook — Business Strategy / Product Strategy

**Status:** researched proposal; not installed, executed, authenticated or benchmarked. **Target:** Claude Desktop human-facing Principal, Ubuntu persistent factory.

## Workflow owner and decision rule
**Default:** Anthropic product-management plugin in Cowork/Claude Code plus BMAD Analyst (`BP`, `MR`, `DR`, `CR`, `PRFAQ`) for strategy discovery. Use established frameworks such as Working Backwards PRFAQ, SWOT, Porter Five Forces and scenario planning as analysis methods, not fictional software packages.

## Existing projects and official references
- Anthropic product-management plugin — https://github.com/anthropics/knowledge-work-plugins
- BMAD — https://docs.bmad-method.org/reference/skills-and-agents/
- Anthropic sales plugin — https://github.com/anthropics/knowledge-work-plugins
- FRED — https://fred.stlouisfed.org/docs/api/fred/
- SEC EDGAR — https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data

## Exactly when to invoke the methods/tools
1. Clarify decision rights, horizon, customer, geography, unit economics and risk appetite.
2. Discovery → BMAD Analyst market/domain/competitive research and evidence-backed customer problem.
3. Alternatives → PRFAQ for customer-facing venture, SWOT/Five Forces only with cited inputs, model uncertainties and counterfactuals.
4. Quantify market size with bottom-up and top-down triangulation and assumptions.
5. Strategy → decision memo, options, tradeoffs, leading indicators and kill criteria; get stakeholder approval.
6. Execution → hand off approved initiatives to Product/Software/Marketing/Finance; track measured outcomes, not just launch completion.
7. Review → independent challenge of sources and assumption sensitivity.

## Placement, dependencies and connection plan
Human: Claude Desktop, CRM/docs connectors only if accounts exist, BMAD needs supported skill runtime. Ubuntu: Python notebooks/spreadsheets and versioned research evidence; no standalone strategy MCP server required.

## Domain quality gates
Credible market evidence, explicit uncertainty, defensible financial assumptions, alternative explanation, measurable outcome and approval of major business decisions.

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
