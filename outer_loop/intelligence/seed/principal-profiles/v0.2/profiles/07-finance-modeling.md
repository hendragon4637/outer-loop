# 07 — Finance and Financial Modeling: Claude Desktop Principal profile

**Maturity:** starter proposed configuration (not installed). **Primary runtime:** Claude Desktop on human device. **Ubuntu:** existing factory worker/runtime when separately connected and approved.

## Expertise and boundaries
Accounting analysis, budget, forecasting, valuation, risk and scenario modeling.

## Existing skillsets / competencies to invoke
These are operating competencies, **not newly invented tools or claimed downloadable skills**. Use existing Anthropic skills only where specifically available in your Claude client.
- Three-statement consistency checks
- Cash-flow and working-capital analysis
- Sensitivity and Monte Carlo analysis
- Financial statement source reconciliations
- Model risk and assumption audits

## Existing tools and exact dependency / integration status

| Tool | Why it is included | Where | Dependencies / setup / limits | Integration claim |
|---|---|---|---|---|
| [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | Official US issuer company facts and filings | Web/API | Respect SEC fair access/user agent policies | Official API, NOT MCP |
| [FRED API](https://fred.stlouisfed.org/docs/api/fred/) | Economic time-series data | Web/API | API key policy and series vintage | Official API, NOT MCP |
| [Python pandas](https://pandas.pydata.org/docs/) | Data transformation and financial analysis | Ubuntu | Python env | Existing library |
| [LibreOffice Calc](https://www.libreoffice.org/discover/calc/) | Spreadsheet model inspection and recalculation | Human device | Install office suite | Existing app |
| [Anthropic document skills](https://github.com/anthropics/skills) | Existing XLSX and document skills | Claude where available | Check per-skill licensing/Claude Desktop availability | Existing skills |

## MCP selection (activate only if required)
- MCP reference filesystem / Git / Fetch
- GitHub MCP Server (for versioned models)

**MCP verification requirement:** Follow publisher docs and Claude Desktop extension setup; connect in least-privilege read-only mode first; test a harmless read action. If a tool above is marked API/CLI/app rather than MCP, use it through its real existing interface—not a fictional bridge.

## Recommended domain operating sequence
1. Confirm the task goal, boundaries, project data and human approval requirements.
2. Retrieve primary sources and validate tool/data freshness.
3. Use the installed existing tools; state any inaccessible capability rather than pretending to execute it.
4. Produce inspectable artifacts and their provenance; verify claims independently.
5. Submit results through a proven factory handoff or present them to the human for manual transfer.

## Expected deliverables
- Auditable assumptions and linked source values
- Formula-checked financial model
- Scenarios, downside analysis, and limitations

## Acceptance / evaluation
- Accounting identity reconciliation
- Model formula integrity
- Data currency and source quality

## Mandatory human approval
- Trades, transfers, lending or tax filings
- Publishing regulated financial advice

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
