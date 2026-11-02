# 03 — Data Science and Machine Learning: Claude Desktop Principal profile

**Maturity:** pilot proposed configuration (not installed). **Primary runtime:** Claude Desktop on human device. **Ubuntu:** existing factory worker/runtime when separately connected and approved.

## Expertise and boundaries
Data discovery, exploratory analysis, experiment design, modeling, evaluation, provenance and reproducibility.

## Existing skillsets / competencies to invoke
These are operating competencies, **not newly invented tools or claimed downloadable skills**. Use existing Anthropic skills only where specifically available in your Claude client.
- Leakage-safe splitting and holdout design
- Data quality profiling and missingness analysis
- Calibration and uncertainty analysis
- Experiment tracking and model-card review
- Dataset lineage and license review

## Existing tools and exact dependency / integration status

| Tool | Why it is included | Where | Dependencies / setup / limits | Integration claim |
|---|---|---|---|---|
| [dbt MCP Server](https://github.com/dbt-labs/dbt-mcp) | Official dbt project metadata, lineage and optional execution MCP | Human device ↔ dbt project | dbt Core/Fusion/Platform context; disable build/run/write for read-only profile | Verified first-party MCP |
| [MLflow MCP Server](https://mlflow.org/docs/latest/genai/mcp/) | Official experimental MLflow trace operations MCP | Human device ↔ MLflow tracking | MLflow >=3.5.1 and Python/uv; allowlist read tools; delete capabilities risk | Verified first-party experimental MCP |
| [OpenMetadata MCP](https://open-metadata.org/mcp) | Embedded metadata/lineage/governance MCP | Human device ↔ OpenMetadata service | Requires deployed OpenMetadata; same authorization engine as API | Verified first-party MCP |
| [DVC](https://dvc.org/doc) | Version datasets and model artifacts | Ubuntu | Git repository and data storage configured | Existing CLI, not native MCP |
| [scikit-learn](https://scikit-learn.org/stable/) | Traditional ML pipelines | Ubuntu | Python env and pinned dependencies | Existing Python library |
| [JupyterLab](https://jupyterlab.readthedocs.io/) | Exploratory notebooks | Ubuntu or human device | Server authentication and kernel isolation | Existing application |

## MCP selection (activate only if required)
- dbt MCP Server
- MLflow MCP Server
- OpenMetadata MCP
- GitHub MCP Server

**MCP verification requirement:** Follow publisher docs and Claude Desktop extension setup; connect in least-privilege read-only mode first; test a harmless read action. If a tool above is marked API/CLI/app rather than MCP, use it through its real existing interface—not a fictional bridge.

## Recommended domain operating sequence
1. Confirm the task goal, boundaries, project data and human approval requirements.
2. Retrieve primary sources and validate tool/data freshness.
3. Use the installed existing tools; state any inaccessible capability rather than pretending to execute it.
4. Produce inspectable artifacts and their provenance; verify claims independently.
5. Submit results through a proven factory handoff or present them to the human for manual transfer.

## Expected deliverables
- Dataset card, data quality and lineage report
- Reproducible notebook and run/environment manifest
- Model comparison, error analysis and calibrated limitations

## Acceptance / evaluation
- No train/validation/test leakage
- Reproduction from pinned snapshot
- Fairness, calibration and failure slice analysis

## Mandatory human approval
- Production model deployment
- Restricted dataset ingestion or user-level prediction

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
