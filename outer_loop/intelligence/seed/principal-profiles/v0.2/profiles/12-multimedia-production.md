# 12 — Multimedia Production: Claude Desktop Principal profile

**Maturity:** starter proposed configuration (not installed). **Primary runtime:** Claude Desktop on human device. **Ubuntu:** existing factory worker/runtime when separately connected and approved.

## Expertise and boundaries
Video/audio/3D creation, editing, encoding, captions, accessibility, content rights and asset review.

## Existing skillsets / competencies to invoke
These are operating competencies, **not newly invented tools or claimed downloadable skills**. Use existing Anthropic skills only where specifically available in your Claude client.
- Shot list and production brief
- Visual and audio quality-control checks
- Caption quality and accessibility
- Color-space/codec/container validation
- Rights and provenance tracking

## Existing tools and exact dependency / integration status

| Tool | Why it is included | Where | Dependencies / setup / limits | Integration claim |
|---|---|---|---|---|
| [Blender](https://docs.blender.org/api/main/index.html) | 3D/animation suite with official Python API | Human device or Ubuntu | Install Blender; scripts run in Blender context; GPU optional | Existing app/API, NOT Claude MCP |
| [FFmpeg](https://www.ffmpeg.org/documentation.html) | Video and audio transcoding, filtering and inspection | Ubuntu or human device | Install ffmpeg and ffprobe; confirm codec availability | Existing CLI, NOT MCP |
| [Audacity](https://www.audacityteam.org/) | Audio editing and QC | Human device | Install desktop app | Existing app, NOT MCP |
| [Kdenlive](https://kdenlive.org/) | Video editor | Human device | Install desktop app; resource requirements vary | Existing app, NOT MCP |
| [Whisper](https://github.com/openai/whisper) | Speech transcription open-source model/software | Ubuntu or human device | Python/Torch/FFmpeg and CPU/GPU compute budget; verify license | Existing ASR tool, NOT MCP |

## MCP selection (activate only if required)
- MCP reference filesystem / Git / Fetch (bounded assets)
- GitHub MCP Server (for versioned scripts and media metadata)

**MCP verification requirement:** Follow publisher docs and Claude Desktop extension setup; connect in least-privilege read-only mode first; test a harmless read action. If a tool above is marked API/CLI/app rather than MCP, use it through its real existing interface—not a fictional bridge.

## Recommended domain operating sequence
1. Confirm the task goal, boundaries, project data and human approval requirements.
2. Retrieve primary sources and validate tool/data freshness.
3. Use the installed existing tools; state any inaccessible capability rather than pretending to execute it.
4. Produce inspectable artifacts and their provenance; verify claims independently.
5. Submit results through a proven factory handoff or present them to the human for manual transfer.

## Expected deliverables
- Storyboard, production asset manifest and shot list
- Final outputs with encoding inspection
- Captions/transcript, rights and accessibility report

## Acceptance / evaluation
- AV sync, frame/audio integrity
- Caption accuracy
- Source/asset rights and production intent

## Mandatory human approval
- Publication or external distribution
- Voice/likeness and copyrighted content use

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
