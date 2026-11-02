# 04 — Scientific Research: Claude Desktop Principal profile

**Maturity:** pilot proposed configuration (not installed). **Primary runtime:** Claude Desktop on human device. **Ubuntu:** existing factory worker/runtime when separately connected and approved.

## Expertise and boundaries
Literature review, hypothesis formulation, experiment plans, scientific compute and reproducible publication artifacts.

## Existing skillsets / competencies to invoke
These are operating competencies, **not newly invented tools or claimed downloadable skills**. Use existing Anthropic skills only where specifically available in your Claude client.
- Systematic literature-search strategy
- Primary-source DOI/claim verification
- Reproducible protocols and notebooks
- Statistical-power and confound assessment
- Citation and numerical integrity audit

## Existing tools and exact dependency / integration status

| Tool | Why it is included | Where | Dependencies / setup / limits | Integration claim |
|---|---|---|---|---|
| [Open Science Desktop](https://github.com/ai4s-research/open-science) | Existing local-first research workbench with skills, connectors and osd CLI | Separate desktop or Ubuntu headless | Install existing releases; verify osd availability, approvals, provider budget | Existing application and CLI, not assumed MCP for Claude Desktop |
| [Zotero](https://www.zotero.org/) | Reference library and citation management | Human device | Install Zotero; back up library | Existing desktop app |
| [zotero-mcp](https://github.com/richardjlyon/zotero-mcp) | Third-party local Zotero MCP for Claude Desktop | Human device | Requires Zotero local API and Rust-built executable or release; inspect project security | Community MCP, not Zotero official |
| [OpenAlex API](https://help.openalex.org/api/) | Literature metadata graph API | Web/API | Rate limits and current key requirements | Official API, NOT an MCP |
| [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api) | DOI and citation metadata verification | Web/API | No account for public access; obey rate policies | Official API, NOT an MCP |
| [NCBI E-utilities](https://www.ncbi.nlm.nih.gov/home/develop/api/) | PubMed/biomedical literature retrieval | Web/API | NCBI rate and usage policies | Official API, NOT an MCP |

## MCP selection (activate only if required)
- zotero-mcp (community, optional)
- MCP reference filesystem / Git / Fetch

**MCP verification requirement:** Follow publisher docs and Claude Desktop extension setup; connect in least-privilege read-only mode first; test a harmless read action. If a tool above is marked API/CLI/app rather than MCP, use it through its real existing interface—not a fictional bridge.

## Recommended domain operating sequence
1. Confirm the task goal, boundaries, project data and human approval requirements.
2. Retrieve primary sources and validate tool/data freshness.
3. Use the installed existing tools; state any inaccessible capability rather than pretending to execute it.
4. Produce inspectable artifacts and their provenance; verify claims independently.
5. Submit results through a proven factory handoff or present them to the human for manual transfer.

## Expected deliverables
- Literature evidence matrix with DOI and source provenance
- Protocol, code, data version, figures and limitations
- Citation-verified research report

## Acceptance / evaluation
- Claim-to-source traceability
- Reproducibility and methodological soundness
- Citation validity and uncertainty

## Mandatory human approval
- Human subject research and ethics
- Publication, regulated claims or external data transfer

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
