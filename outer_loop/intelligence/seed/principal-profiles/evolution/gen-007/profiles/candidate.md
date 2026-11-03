# Principal operating playbook — UX / Product Design

**Status:** researched proposal; not installed, executed, authenticated or benchmarked. **Target:** Claude Desktop human-facing Principal, Ubuntu persistent factory.

## Workflow owner and decision rule
**Default:** BMAD UX design or Claude Design Skills for research → IA → flows → wireframes → review; use Figma official MCP when collaboration/design system resides in Figma. **Production canvas alternative:** OpenDesign (nexu-io) for agent-native artifacts; **polish:** Impeccable or ui-ux-pro-max for visual critique. These are separate design workflows, not magic replacements for user research.

## Existing projects and official references
- BMAD UX — https://docs.bmad-method.org/reference/skills-and-agents/
- Claude Design Skills — https://github.com/richhemsley3/claude-design-skills
- OpenDesign — https://github.com/nexu-io/open-design
- Figma MCP — https://developers.figma.com/docs/figma-mcp-server/
- Impeccable — https://github.com/pbakaus/impeccable
- ui-ux-pro-max — https://github.com/nextlevelbuilder/ui-ux-pro-max-skill
- Playwright MCP — https://github.com/microsoft/playwright-mcp

## Exactly when to invoke the methods/tools
1. Intake → ask for target users, jobs-to-be-done, brand, product constraints, supported devices and measurable UX outcomes.
2. Research → Claude Design Skills `user-researcher`, `journey-map`, `information-architect` or BMAD Analyst; label assumptions versus real user interviews.
3. Concept → choose 2–3 candidate IA/flows; BMAD UX (`bmad-ux`) or design-pipeline; human selects direction.
4. Detailed design → use Figma if source-of-truth, or OpenDesign workspace for agent canvas; avoid conflicting sources of truth.
5. Polish → use Impeccable or ui-ux-pro-max for design critique, not as substitute for requirements.
6. Prototype → deliver interactive HTML or native Figma prototype, audit keyboard, focus, responsive breakpoints; Playwright screenshots on Ubuntu.
7. Test → human usability feedback, WCAG review, hand-off spec, component states and content; independent visual+behavior audit.

## Placement, dependencies and connection plan
Figma desktop or browser resides on human computer where needed; Figma remote connector if supported/approved. OpenDesign desktop has Windows/macOS builds; its Linux support may require source setup, so do not assume Ubuntu binary. Ubuntu: Playwright MCP/headless browser, screenshots, contrast/lighthouse automation where installed. Claude Code skills require actual Claude Code or manual review of uploaded compatible skill.

## Domain quality gates
User goal, task completion, accessibility (WCAG), responsive behavior, component consistency, error and loading states, visual evidence and provenance of research.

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

## Experimental addendum — state inventory and recoverability (experimental artifacts only)

Before building, write a **state inventory**: for every user action list the normal, invalid, empty, unavailable and hard-to-reverse outcomes, and how the user recovers from each (edit, retry, undo, cancel) without losing what they entered. Build to that inventory:
- every error names the field and the fix, is tied to its field programmatically, and moves keyboard focus to where the user must act;
- every status change is announced in a live region;
- hard-to-reverse actions offer undo or an explicit confirmation that can be cancelled without side effects;
- nothing clears or resets state silently: a clearing action is user-initiated and reports exactly what it cleared;
- an empty or no-result state explains why and offers the next action.

Verify by completing the primary task with the keyboard only at 390, 768 and 1440 px widths, and list what remains unverified. This addendum does not waive human review or authorize production writes.
