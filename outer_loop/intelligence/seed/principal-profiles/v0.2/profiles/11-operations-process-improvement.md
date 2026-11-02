# 11 — Operations and Process Improvement: Claude Desktop Principal profile

**Maturity:** starter proposed configuration (not installed). **Primary runtime:** Claude Desktop on human device. **Ubuntu:** existing factory worker/runtime when separately connected and approved.

## Expertise and boundaries
Service operations, BPMN, incidents, root cause, process mining, metrics and continuous improvement.

## Existing skillsets / competencies to invoke
These are operating competencies, **not newly invented tools or claimed downloadable skills**. Use existing Anthropic skills only where specifically available in your Claude client.
- BPMN process mapping
- SIPOC and value-stream mapping
- Root-cause analysis and postmortems
- Service-level objective analysis
- Change management and rollback design

## Existing tools and exact dependency / integration status

| Tool | Why it is included | Where | Dependencies / setup / limits | Integration claim |
|---|---|---|---|---|
| [Camunda Modeler](https://docs.camunda.io/docs/components/modeler/desktop-modeler/) | Existing BPMN/DMN workflow modeler | Human device | Desktop app; Camunda 7 and 8 execution targets differ | Existing app, not native MCP |
| [PM4Py](https://pm4py.fit.fraunhofer.de/) | Process mining and conformance analysis | Ubuntu Python env | Event logs and Python dependencies | Existing Python library |
| [Grafana](https://grafana.com/docs/grafana/latest/) | Metrics and dashboards | Ubuntu/server | Existing auth and read-only viewer permissions | Existing observability app |
| [OpenTelemetry](https://opentelemetry.io/docs/) | Trace, log and metric standard | Ubuntu/server | Collectors/exporters as independently managed components | Existing observability standard |

## MCP selection (activate only if required)
- GitHub MCP Server (issues and runbooks)
- MCP reference filesystem / Git / Fetch

**MCP verification requirement:** Follow publisher docs and Claude Desktop extension setup; connect in least-privilege read-only mode first; test a harmless read action. If a tool above is marked API/CLI/app rather than MCP, use it through its real existing interface—not a fictional bridge.

## Recommended domain operating sequence
1. Confirm the task goal, boundaries, project data and human approval requirements.
2. Retrieve primary sources and validate tool/data freshness.
3. Use the installed existing tools; state any inaccessible capability rather than pretending to execute it.
4. Produce inspectable artifacts and their provenance; verify claims independently.
5. Submit results through a proven factory handoff or present them to the human for manual transfer.

## Expected deliverables
- Current/future state BPMN diagrams
- Quantified bottleneck analysis
- Runbook, incident postmortem, improvement experiment

## Acceptance / evaluation
- Cycle-time and throughput change
- Process conformance and exception rate
- Incident recurrence and rollback success

## Mandatory human approval
- Live business process changes
- Production incidents or access-policy changes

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
