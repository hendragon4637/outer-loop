# Claude Desktop setup plan and supported execution surfaces

## Three distinct surfaces
- **Claude Desktop chat:** use supported Skills uploaded via Customize → Skills and Connectors; remote connectors originate from Anthropic cloud, and local desktop extensions or local MCPs are a separate mechanism. Verify the exact client version and user entitlement before enabling.
- **Claude Cowork:** Anthropic's knowledge-work-plugins are primarily meant here; some plugin capabilities work in Claude Code. Do not assume every Cowork plugin command appears in regular chat.
- **Claude Code:** BMAD, Spec Kit, ECC, Matt Pocock, Remotion and many repository skills assume coding-agent filesystem commands/hooks. These must execute in an explicitly installed Claude Code runtime (or another *documented supported* agent). A Principal can coordinate a Claude Code worker without migrating the principal out of Desktop chat.

Sources: https://support.claude.com/en/articles/11725091-when-to-use-desktop-and-web-connectors ; https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp ; https://support.claude.com/en/articles/12512180-use-skills-in-claude ; https://github.com/anthropics/knowledge-work-plugins

## Placement
| Component | Human Windows/Mac | Ubuntu factory | Notes |
|---|---|---|---|
| Claude Desktop Principal | yes | no | human-facing goals, decisions, approvals |
| Claude Code or Cowork specialist | optional, only if available | not an approved Ubuntu LLM runtime; use Windows/Mac clients only | separate from Desktop chat |
| Playwright MCP/headless browsers | client or bridge | preferred; already user-installed | isolate per probe; verify transport and LAN reachability |
| GitHub connector | Claude remote service | Git operations/worktrees | least privilege, protected branches |
| Figma/OpenDesign/Pencil | usually human GUI | render/test where supported | no forced Ubuntu GUI deployment |
| Jupyter/MLflow/DVC/dbt/compute | lightweight access | preferred | servers and credentials remain on Ubuntu |
| Zotero desktop | human if used | optional exported library | community MCP requires separate review |
| CAD/Blender 3D | workstation GUI optional | headless only with isolation | Blender official MCP is unsafe by default |
| FIES/Inner Loop/Outer Loop/goal registry | inspect via approved tools | owns persistent execution | no claim of complete current implementation |

## Practical onboarding (no invented bridge)
1. Update Claude Desktop on Windows/Mac, verify chat, skills, connectors, local MCP support and current permission prompts.
2. Install only the needed documented upstream workflow on its **actual** compatible runtime; choose *one* primary orchestration methodology per project.
3. Configure an existing publisher-maintained MCP or connector; for an Ubuntu private-LAN server use a supported local stdio MCP process or vetted already-installed bridge on the human device. **Never** enter a private LAN address into Claude's cloud remote connector expecting it to work.
4. Use a restricted provisioning channel (human approved, fixed commands) separate from task worker access; do not turn green-line provisioning into general shell access.
5. Run read-only smoke tests, then bounded artifact tests, then an approval-gated write test.
6. Log tool versions, environment, identities, expense and result traces. Roll back each integration independently.

## Caveats
- Anthropic's repository skills may be source-available or example code; licensing differs per skill.
- External projects have their own update and supply-chain risks; pin a reviewed release/commit and audit dependencies, not `latest` blindly.
- OpenDesign's official releases document Windows/macOS desktop binaries; Linux builds may require source setup.
- The official Blender MCP warns that generated code is executed without guardrails. Treat it as a high-risk experiment inside a VM.

## Current architecture override (2026-11)
Claude Desktop remains the single Principal. Model-driven specialist sessions including Claude Code, Antigravity or ChatGPT Work (only if actually supported, installed and authorized) run from human Windows/Mac devices. Ubuntu runs persistent infrastructure and deterministic tools; its OpenCode service must not be used for LLM work. Do not treat method names in the Markdown as installed commands or as a license to provision the Ubuntu device. Verify exact application/client surface and invocation path per `dependency-placement.json`. No implicit client-to-client automation is claimed.
