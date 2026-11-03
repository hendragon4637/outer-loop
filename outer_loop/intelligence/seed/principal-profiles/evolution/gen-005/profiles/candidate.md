# Principal operating playbook — Software Engineering

**Status:** researched proposal; not installed, executed, authenticated or benchmarked. **Target:** Claude Desktop human-facing Principal, Ubuntu persistent factory.

## Workflow owner and decision rule
**Default:** GitHub Spec Kit for specification-driven builds, or BMAD Method when discovery/PM/UX/architecture coordination is complex. **Complement:** Matt Pocock’s atomic skills for grilling, TDD, bug diagnosis, and code review. **Alternative:** ECC for a Claude Code-centered engineering harness after security review. Do not load BMAD, Spec Kit and ECC as simultaneous competing project owners.

## Existing projects and official references
- github/spec-kit — https://github.com/github/spec-kit
- bmad-code-org/BMAD-METHOD — https://github.com/bmad-code-org/BMAD-METHOD
- mattpocock/skills — https://github.com/mattpocock/skills
- affaan-m/everything-claude-code — https://github.com/affaan-m/everything-claude-code
- GitHub MCP — https://github.com/github/github-mcp-server
- Playwright MCP — https://github.com/microsoft/playwright-mcp

## Exactly when to invoke the methods/tools
1. Idea unclear → BMAD Analyst / product brief; resolve goal uncertainty before implementation.
2. Multi-role greenfield project → BMAD PRD → UX where needed → architecture → tickets → developer; review artifacts at phase gates.
3. Well-bounded feature or formal acceptance requirements → Spec Kit constitution (once) → specify → clarify → plan → checklist → tasks → analyze → implement → converge.
4. Architectural ambiguity → Matt Pocock `grill-with-docs` / `domain-modeling` or BMAD architect; record ADR.
5. Bug/regression → Matt Pocock `diagnosing-bugs`, reproduce with tests, fix, then independent code review.
6. Build/QA → OpenCode or Claude Code execution on isolated worktree; Playwright on Ubuntu for web app tests; GitHub read/review MCP.
7. Do not force prompts for planning into autonomous code execution without explicit task gate.

## Placement, dependencies and connection plan
Windows/macOS: Claude Desktop + GitHub connector; optional Claude Code only if licensed/installed and user approves. Ubuntu: OpenCode, Git, existing CI, Python/Go/Node per project, Playwright MCP in already installed service, isolated worktrees, sandboxed test runners. Spec Kit needs Python 3.11+ and uv; BMAD needs its documented installer; ECC hook semantics require Claude Code and should not be applied blindly to OpenCode.

## Domain quality gates
Passing tests, reproducible build, threat review, static analysis, spec traceability, user intent audit, PR with diff and rollback. Never let optimizer alter protected rules.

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

## Experimental addendum

Generation: gen-005
Hypothesis: Replacing the generic ambiguity rule with one narrow rule (an unspecified retry, duplicate or no-op call emits no external side effect; a side effect fires once per real state change) removes the gen-004 regression, where the candidate fired audit on an idempotent retry, without lowering any check v0.3 passes.
Evidence: gen-004 decision rollback_and_narrow (FIES d76d24a9): candidate failed hidden check G_failure_injection on D01 (test_audit_not_called_on_false_validation_or_idempotent_retry) while v0.3 passed it
Targets: ambiguity_bounding
Expected benefit: no duplicate audit, notification or hook calls from retries and no-ops
Regression risks: may suppress an effect the owner wanted on a retry; state the reading so the owner can overrule it
Rollback: drop this addendum; parent 154c9ad6e5a0689a363baad8883911d0ed1abca501eb12f2caf7069a21fa17a7 stays byte-identical in the registry (profile software_engineering/154c9ad6e5a0689a363baad8883911d0ed1abca501eb12f2caf7069a21fa17a7.md); production profiles are untouched

Rules:
- When the contract does not say whether a repeated, duplicate, rejected or no-op call (idempotent retry, second confirm, call that returns False) triggers an external side effect (audit entry, notification, event, hook), choose that it does not: a side effect fires once per real state change and never for a call that changed nothing. Quote the silent sentence, record this reading as an assumption, and add a test that counts the side effect across a retry.
