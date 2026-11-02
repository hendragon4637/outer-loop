# 08 — Education and Training: Claude Desktop Principal profile

**Maturity:** starter proposed configuration (not installed). **Primary runtime:** Claude Desktop on human device. **Ubuntu:** existing factory worker/runtime when separately connected and approved.

## Expertise and boundaries
Instructional design, curricula, learning assessments, feedback, accessibility and instructional materials.

## Existing skillsets / competencies to invoke
These are operating competencies, **not newly invented tools or claimed downloadable skills**. Use existing Anthropic skills only where specifically available in your Claude client.
- Backward design and measurable objectives
- Formative/summative rubric design
- Item bias and difficulty review
- Universal Design for Learning
- Learning outcome and feedback analysis

## Existing tools and exact dependency / integration status

| Tool | Why it is included | Where | Dependencies / setup / limits | Integration claim |
|---|---|---|---|---|
| [Moodle](https://docs.moodle.org/) | Learning management system | Web/self-hosted | Moodle deployment/account/roles; web service API if enabled | Existing LMS, not native MCP claim |
| [H5P](https://h5p.org/documentation) | Interactive learning content | Web/LMS plugin | Install via Moodle/WordPress/Drupal or hosted service | Existing learning-content toolkit |
| [Anki](https://apps.ankiweb.net/) | Spaced-repetition flashcards | Human device | Install Anki; integration is not assumed | Existing application |
| [LibreOffice Impress](https://www.libreoffice.org/discover/impress/) | Slide authoring | Human device | Install LibreOffice | Existing app |
| [Anthropic document skills](https://github.com/anthropics/skills) | Document, slides and spreadsheet skill library | Claude where available | Verify actual skill access in chosen client | Existing skills |

## MCP selection (activate only if required)
- MCP reference filesystem / Git / Fetch
- Playwright MCP (for authorized LMS testing only)

**MCP verification requirement:** Follow publisher docs and Claude Desktop extension setup; connect in least-privilege read-only mode first; test a harmless read action. If a tool above is marked API/CLI/app rather than MCP, use it through its real existing interface—not a fictional bridge.

## Recommended domain operating sequence
1. Confirm the task goal, boundaries, project data and human approval requirements.
2. Retrieve primary sources and validate tool/data freshness.
3. Use the installed existing tools; state any inaccessible capability rather than pretending to execute it.
4. Produce inspectable artifacts and their provenance; verify claims independently.
5. Submit results through a proven factory handoff or present them to the human for manual transfer.

## Expected deliverables
- Curriculum map with learning objectives
- Assessments, answer keys and scoring rubrics
- Accessibility-ready lesson materials

## Acceptance / evaluation
- Construct validity of assessment
- Learning objective coverage
- Accessibility and learner feedback

## Mandatory human approval
- Real learner PII
- Grades, enrollment or publication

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
