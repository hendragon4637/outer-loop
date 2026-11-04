# Methodology selection — dispatch policy for all 12 domains

| Domain | Default methodology/workflow | Invoke at | Alternatives / composable tools | Runtime caveat |
|---|---|---|---|---|
| Software | Matt Pocock Skills as primary spec-driven workflow for smaller projects; BMAD as the alternative primary for complex or multidisciplinary projects (select one) | intake/spec through implementation | ECC as optional engineering practices only, not an orchestrator; Spec Kit is not used | commands generally coding-agent only; verify in the actual supported client |
| UX | BMAD UX or Claude Design Skills pipeline | research → design → audit | OpenDesign agent canvas, Figma MCP, Impeccable polish | desktop UI not equal MCP |
| Data science | K-Dense scientific skills + CRISP-DM-style data science lifecycle | question → EDA → model → evaluate | Open Science Desktop, MLflow, DVC, dbt | skill deps per project |
| Scientific research | K-Dense + protocol/reproducibility workflow | search → study → replicate | Open Science Desktop, Zotero, OpenAlex | evidence/DOI verification |
| Strategy | BMAD Analyst + PRFAQ and scenario planning | opportunity and major decision | Anthropic product management plugin | Cowork/Claude Code plugin |
| Marketing | Anthropic marketing plugin | audience → campaign → measurements | SEO official guidance, analytics connectors | approvals for publishing/spend |
| Finance | Anthropic finance plugin + Excel skill | close/model/variance | EDGAR/FRED, Python spreadsheet calculations | accounting control and approved write |
| Education | joelrkohlman instructional-design ADDIE/SAM | training needs → course → evaluation | H5P/Moodle, document skills | verify skill upload/interface |
| Engineering | K-Dense methods + formal design reviews | requirements → simulation → signoff | FreeCAD/OpenSCAD/CalculiX/OpenFOAM | qualified review / risk controls |
| Legal | Anthropic legal plugin + IRAC | issue → primary sources → memo | agentskills.legal as reviewed alternative | jurisdiction/date/counsel |
| Operations | Lean/DMAIC + BPMN + PM4Py | baseline → bottleneck → pilot → sustain | Anthropic productivity and small-business plugins | observe before automate |
| Multimedia | Remotion skills + production pipeline | brief → storyboard → render → QC | Blender official MCP (isolated), FFmpeg | generated Blender code unsafe |

## No-framework rule
A domain methodology is guidance, not an excuse to install every library or start every phase. Route a small task directly to its existing minimal tool and retain the same acceptance and evidence gates. All methods can be skipped when disproportional to scope, with reason recorded.

## Runtime decision rule
Every selected methodology must resolve a compatible, actually available human-device LLM client or an explicitly non-LLM Ubuntu runtime according to `dependency-placement.json`. `installed` without matching host, transport and successful smoke evidence is not `verified`. Do not install on Ubuntu to satisfy a human-device-only dependency; pause or use an approved documented alternative.
