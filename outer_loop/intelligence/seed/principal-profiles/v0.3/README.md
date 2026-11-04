# Claude Desktop Principal Operating System — researched v0.3

This is a set of **operating playbooks**, not a list of tools and not a newly invented MCP implementation. The twelve domain documents explain which existing methodology to choose, when to invoke it, runtime placement, verification and escalation.

## Read first
1. `CLAUDE_DESKTOP_DEPLOYMENT.md` — what works in Claude Desktop chat versus Cowork/Claude Code.
2. `PRINCIPAL_CORE_OPERATIONS.md` — immutable authority and full factory lifecycle.
3. `METHOD_SELECTION_MATRIX.md` — framework selection and operating time.
4. `domains/*.md` — one profile per domain.
5. `SOURCES_AND_VERIFICATION.md` — references and research limits.

**No custom MCP server, new skill package, automation bridge or executable code is bundled.** These Markdown operating playbooks are authored guidance about existing upstream projects. Every installation remains optional and subject to upstream documentation, supported client surface, license/security checks, and live smoke tests.

**v0.3 is not a deployable Claude Desktop profile switcher.** Claude Desktop chat custom Skills, desktop extensions, remote connectors and Claude Code plugins differ. Do not paste Claude Code plugin installation instructions into chat and assume they run.

## Mandatory runtime placement preflight
Read `dependency-placement.json` and perform a verified host/connection/smoke preflight before invocation, installing or execution. The manifest declares intended placement but is not proof of installation. See `python3 -m outer_loop.intelligence.dependency_placement --help` for the fail-closed contract validator. Run it from the repository checkout, not from a fabricated remote endpoint.
