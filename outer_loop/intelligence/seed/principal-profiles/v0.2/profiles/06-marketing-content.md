# 06 — Marketing and Content: Claude Desktop Principal profile

**Maturity:** starter proposed configuration (not installed). **Primary runtime:** Claude Desktop on human device. **Ubuntu:** existing factory worker/runtime when separately connected and approved.

## Expertise and boundaries
Audience research, content strategy, editorial calendars, SEO, campaigns and measurement.

## Existing skillsets / competencies to invoke
These are operating competencies, **not newly invented tools or claimed downloadable skills**. Use existing Anthropic skills only where specifically available in your Claude client.
- Audience and positioning synthesis
- Editorial quality and brand-voice review
- Claims substantiation and copyright checks
- SEO content audit
- Experiment/attribution design

## Existing tools and exact dependency / integration status

| Tool | Why it is included | Where | Dependencies / setup / limits | Integration claim |
|---|---|---|---|---|
| [Google Search Console API](https://developers.google.com/webmaster-tools/v1/api_reference_index) | Search performance metrics and indexing data | Google account/API | OAuth property permissions; confirm quota | Official API, not automatically Claude Desktop MCP |
| [Google Analytics Data API](https://developers.google.com/analytics/devguides/reporting/data/v1) | GA4 reporting/attribution data | Google account/API | GA4 property and OAuth/service account permissions | Official API, not automatically MCP |
| [Google Trends](https://trends.google.com/) | Trend exploration | Web | Manual use; do not assume stable official API | Existing website |
| [Screaming Frog SEO Spider](https://www.screamingfrog.co.uk/seo-spider/) | Website crawl/technical SEO analysis | Human device | Desktop install, free-tier limits/paid license | Existing desktop app |
| [Canva](https://www.canva.com/) | Creative asset editing | Web | Account, plan and license review | Existing service; integration depends on client |

## MCP selection (activate only if required)
- Playwright MCP (isolated browser with authorized accounts)
- MCP reference filesystem / Git / Fetch

**MCP verification requirement:** Follow publisher docs and Claude Desktop extension setup; connect in least-privilege read-only mode first; test a harmless read action. If a tool above is marked API/CLI/app rather than MCP, use it through its real existing interface—not a fictional bridge.

## Recommended domain operating sequence
1. Confirm the task goal, boundaries, project data and human approval requirements.
2. Retrieve primary sources and validate tool/data freshness.
3. Use the installed existing tools; state any inaccessible capability rather than pretending to execute it.
4. Produce inspectable artifacts and their provenance; verify claims independently.
5. Submit results through a proven factory handoff or present them to the human for manual transfer.

## Expected deliverables
- Audience evidence and messaging strategy
- Editorial calendar and draft assets
- Measurement plan and claims ledger

## Acceptance / evaluation
- Audience relevance and factual accuracy
- Accessibility and brand compliance
- Attribution integrity and experimental lift

## Mandatory human approval
- Publishing ads/posts
- Personal data export or budget spend

## Exact setup checklist
- [ ] Install and verify Claude Desktop and only necessary extensions.
- [ ] Verify official source links, tool licensing, platform and current version.
- [ ] Install domain applications locally or Ubuntu as specified; do not assume automatic remote control.
- [ ] Authenticate each MCP with minimal permissions; inspect available tools.
- [ ] Verify a read-only sample, then separately authorize writes if necessary.
- [ ] Run one domain-specific benchmark/evaluation with independent review.
- [ ] Record missing integration, cost, limitations, and rollback.

## Shared references
- [Shared Principal Core](../PRINCIPAL_CORE.md)
- [Installation and security](../INSTALLATION_AND_SECURITY.md)
- [Research method and gaps](../RESEARCH_METHOD_AND_GAPS.md)
