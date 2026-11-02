# Research method, status and exclusions

**Research date:** 2026-11-02. **Scope:** public official documentation and publisher-owned repositories, plus clearly marked third-party MCP projects. Links are included in each profile and the registry.

Evidence classes:
- **Verified first-party MCP:** product owner publishes explicit MCP server and instructions (Figma, GitHub, Playwright, dbt, MLflow, OpenMetadata).
- **Reference MCP:** Model Context Protocol team's example/reference server. It is not automatically security-hardened.
- **Community MCP:** third-party integration; not vendor-certified (example: Zotero community MCP).
- **Existing app/CLI/library/API:** real software and official documentation, **not** evidence of Claude Desktop MCP compatibility.
- **Proposed operating skill:** a competency, not a downloadable third-party software artifact. No bespoke skill files are asserted to exist.

Research tradeoffs:
- Favor vendor-maintained MCPs rather than unmaintained listings.
- Avoid assigning fictional capability to software: a browser automation MCP is not a secure sandbox; an API doesn't become MCP by being HTTP; an installed desktop app is not an MCP connection.
- Anthropic's public `anthropics/skills` includes document and example skills, but the Claude Code plugin installation path is not automatically a Claude Desktop plugin. Check the chosen client separately. Some document skills are source-available rather than open-source.
- Model training, research data access, legal/financial sources and CAD all require domain-specific rights and human review.
- Existing Ubuntu factory interfaces and FIES are assumed *architecture targets*, not claimed as installed/verified connectors by this pack.

Not verified in this session: credentials, live authentication, connected MCP tool names, actual Windows/macOS installations, Ubuntu host access, license coverage for user's use, runtime compatibility, benchmark performance, costs. No remote installations or end-to-end probes were run.

Known gaps: no confirmed first-party Claude Desktop MCP for every desktop app listed; no universal automated cross-device worker delegation; no evidence of subscription-based unattended usage of Claude/Gemini through the factory. Do not fill these with invented adapters.
