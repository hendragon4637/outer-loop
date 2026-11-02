# Architecture and Research Decisions — 2026-11-02

## Research conclusion
A **shared non-overridable Principal Core plus lazily loaded domain profiles** is preferable to twelve completely independent agents. It prevents inconsistent security policy, reduces prompt duplication and allows FIES to compare domain-specific behavior. Each profile is a candidate expertise lens, not a proof that a model has professional credentials. Twelve domains are covered, with four priority pilots and eight starter domains.

## Architecture boundary
**Human device**: human + Claude Desktop principal; optional specialist sessions (Claude Desktop, Antigravity, trial ChatGPT). **Private LAN**: separate restricted provisioner for admin-approved fixed actions and a separately authenticated task bridge. **Ubuntu factory**: durable task/goal state, FIES, Inner Loop artifact execution/promotion, Outer Loop independent audit, isolated OpenCode and other runners, GitHub source of truth, Gitea mirror. Cross-device workers use explicit task/result contracts. A model subscription is NOT a transferable API entitlement.

## MCP layering
- **Core always available**: factory task bridge (custom, requires implementation), low-risk scoped read, approvals. Do not expose unrestricted shell.
- **Provisioning only on explicit human steer**: forced-command SSH via local MCP, separate identity, no general task API.
- **Domain MCP on demand**: Figma for design; Playwright for browser tests; GitHub for PRs; scientific discovery services; OpenMetadata/metadata APIs for governed assets; financial government data APIs where relevant; custom wrappers for sandboxed CAD/media jobs.
- **Avoid default all-tool loading**: permissions, costs, prompt overhead and exfiltration risks grow with tool count.

## Verified upstream capabilities and limitations
- Claude Desktop supports local MCP servers/extensions and secret configuration. https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop
- MCP steering group explicitly warns its reference servers are educational, not production-ready. https://github.com/modelcontextprotocol/servers
- MCP tools can intentionally perform impactful filesystem, Git, DB and network actions; least-privilege gateway needed. https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/SECURITY.md
- Figma offers official MCP remote/desktop variants; capabilities/plan requirements differ, and writes need elevated authorization. https://developers.figma.com/docs/figma-mcp-server/
- Playwright MCP offers browser automation via accessibility snapshots; requires Node 20+. Pin the release; isolate browser context. https://playwright.dev/docs/getting-started-mcp
- Open Science Desktop has `osd server`, sessions, provenance and specialist workflows as described by its project; actual gateway/CLI behavior must be tested on your Ubuntu build. https://github.com/ai4s-research/open-science
- Harness² optimizes prompts, memory, skills, tool guidance and related components; its experimental approach is useful, but its candidate findings must not self-authorize protected rule changes. https://github.com/google-research/harness2
- SEC public EDGAR APIs provide filings and XBRL JSON; specific jurisdictions and access/redistribution rules still need review. https://www.sec.gov/search-filings/edgar-application-programming-interfaces
- Blender offers a documented Python API suitable for a sandboxed scripted runner, not necessarily a trusted MCP server. https://docs.blender.org/api/main/index.html

## Tool selection policy
Classify each integration as: A official maintained connector; B upstream community/reference; C custom factory wrapper; D proposed/investigate. Every entry needs version/commit pin, license, auth scheme, environment, transport, operation allowlist, data classification, connectivity test, rollback and owner. Do not declare a generic API to be an MCP server without an actual published/verified adapter.

## Data and evaluation research
- Use user goal/spec and source evidence as acceptance inputs; FIES stores trace/case provenance, independent assessments and disagreements.
- Benchmark pointers (SWE-bench, DS-1000, SciAgentArena, FinQA, LegalBench etc.) are only candidate sources. Original records must be downloaded and license-reviewed, hashed, versioned and split before use.
- OpenMetadata is an optional metadata governance catalog, **not** the source of raw bytes or a substitute for FIES. Graphify is optional source/document knowledge graph extraction, not a gold labeler.
- Validate every discipline with its relevant standards (e.g. WCAG, research methodology, accounting reconciliation, legal jurisdiction) and independent review.

## Proposed deployment phases
**P0 design**: profile manifests, skill templates, fixed authority boundaries (this package). **P1 connection**: factory task MCP and authentication; CI validation; read-only GitHub; software engineering profile. **P2 priority domains**: UX, data science, science with isolated connectors. **P3 evaluation**: FIES campaigns, budget/latency and held-out comparisons, refine domain prompts via controlled Harness Optimization Engine. **P4 expansion**: add remaining domains only as resource needs justify.

## Key unresolved dependencies
Specific Claude Desktop extension compatibility on each human OS; custom factory bridge implementation; precise FIES event schema mapping; official versus third-party adapter maintenance status; OpenMetadata version/API mapping; provider usage and API billing constraints; data licenses; policy for personally identifiable and regulated data. These are integration tasks, not completed features.
