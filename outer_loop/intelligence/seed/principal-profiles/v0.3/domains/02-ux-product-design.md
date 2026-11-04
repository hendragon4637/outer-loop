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
| G4 — Execute | Delegate computation and artifact creation to existing tools, with model-driven work on approved human-device clients and deterministic work on the Ubuntu AI device | approved human-device LLM executor; Ubuntu infrastructure and deterministic domain tools | Artifacts, version IDs, traces and tool versions |
| G5 — Verify | Run tests, domain checks, independent reviewer and compare to spec | Inner Loop verification followed by independent Outer Loop audit | Results, defects, evidence and go/no-go |
| G6 — Learn | Record outcomes and validated methods; avoid promoting unverified tips to policies | FIES and reviewed experience library | Evaluation record, reusable lesson, human decision |

**Runtime boundary:** The Principal in Claude Desktop coordinates and approves; it is not assumed to have a Claude Code plugin runtime. A repository providing `~/.claude/skills`, `.claude/commands`, hooks or slash commands only runs there if an actual supported Claude Code session is present (human device or explicitly installed worker). Claude Desktop chat can use supported uploaded Skills and MCP/connectors, but must not pretend a Claude Code command is available. For any proposed Ubuntu MCP connection, use an existing MCP server with documented transport, a reviewed local stdio-to-LAN bridge where explicitly supported, and per-tool credentials; a Claude account remote connector is cloud-origin and cannot directly reach a private LAN endpoint. Never expose privileged tools simply to solve connectivity.

**Authority boundaries:** No unreviewed production write, payment, publication, legal submission, real-world engineering change, credential access, evaluator change, or automatic merge/deploy. Independent evaluations must not be authored and graded solely by the same candidate agent. Preserve Inner Loop artifact promotion and Outer Loop independent audit as distinct operations.

## Principal startup checklist
1. Confirm which native Claude Desktop skills/connectors are **actually** visible in the current session.
2. Confirm any Claude Code/Cowork-specific workflow is running in its documented host, not simulated in chat.
3. Verify human-device execution client and Ubuntu infrastructure/MCP endpoint, identity, privileges, transport, model/provider budget and isolation.
4. Load latest goal version and relevant domain documents, data rights and acceptance criteria.
5. Run a read-only smoke test; request human authorization before writes or cost-incurring actions.
6. Save source/skill/tool versions, artifacts and verification evidence to durable factory storage.

## Failure / fallback plan
- Tool unavailable: do not invent its output or pretend a command ran. Fall back to manual human-mediated result or pause the particular task.
- Plugin incompatible with Claude Desktop chat: delegate to installed Claude Code/Cowork worker or use instructions only as non-executable references.
- Missing remote access: retain local desktop/LAN route; do not publish the factory to the internet merely to make an MCP connection work.
- Quality gate failed: return defects to Inner Loop; preserve separate Outer Loop review after promotion.

## Mandatory dependency-placement preflight (runtime alignment)

Before any tool installation or execution, retrieve the version-pinned `dependency-placement.json` from this playbook directory and run the factory's read-only placement validator. A dependency MUST have an explicit installation host, execution host, invocation host, transport, permission and verifiable readiness probe. **Do not infer a host from available shell access.** Missing/contradictory verification means block that path and request an authorized remedy, or select only an explicitly approved fallback. Record playbook SHA, dependency manifest SHA, proof of smoke checks and any fallback with the task evidence. These checks do not alter the existing G0–G6, Inner Loop, Outer Loop or FIES lifecycle.

**Hard runtime boundary:** Claude Desktop on Windows/Mac is the sole human-facing Principal. Model-driven reasoning, authoring, specialist implementation and LLM-assisted review are performed by specifically approved LLM clients on the human devices (or their authorized cloud provider runtimes), not by Ubuntu OpenCode. Ubuntu is permitted to run Git, databases, FIES, browser automation, headless rendering, deterministic tests, service containers and other non-LLM computation. Vendor-hosted services run at their own external hosts. A method named in a playbook is not evidence that its compatible Skill, plugin, application or MCP connection is installed.

**Approval boundary:** Do not automatically install a missing dependency, publish a private LAN service, grant credentials, change production, modify hidden evaluation tests or promote a playbook. A mere JSON `verified` claim is not a smoke test; use real tool observations from the right client and host, with the narrowest necessary permissions.
