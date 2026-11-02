# Research evidence and limits — verified public source pointers (2026-11-02)

**Evidence class:** Project/publisher's published documentation is evidence the *product/method exists and claims these capabilities*, not a live test that it works in your environment. Community projects are marked as such; license and security need checking before deployment.

## Principal platform, skills and integrations
- https://support.claude.com/en/articles/11725091-when-to-use-desktop-and-web-connectors — Anthropic client/connector boundaries.
- https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp — cloud-origin remote MCP limitation.
- https://support.claude.com/en/articles/12512180-use-skills-in-claude — skill upload and enabled features.
- https://github.com/anthropics/skills — official example and document skills.
- https://github.com/anthropics/knowledge-work-plugins — official role plugins for Cowork/Claude Code; finance/legal/marketing/data/productivity/product-management and more.

## Existing development and design operating methods
- https://github.github.io/spec-kit/ — GitHub Spec Kit; spec→plan→tasks→implement→converge; review before executing.
- https://docs.bmad-method.org/reference/skills-and-agents/ — BMAD Analyst/PM/PO/Architect/Dev/UX skills and phases.
- https://github.com/mattpocock/skills — small technical skills, not full SDLC owner.
- https://github.com/affaan-m/everything-claude-code — ECC; runtime compatibility and hooks need validation.
- https://github.com/richhemsley3/claude-design-skills — community 18-skill UI/UX pipeline.
- https://github.com/nexu-io/open-design — OpenDesign workspace and documented agent adapters.
- https://developers.figma.com/docs/figma-mcp-server/ — official Figma MCP.
- https://github.com/microsoft/playwright-mcp — official Playwright MCP.
- https://github.com/pbakaus/impeccable — design polish skills, verify release.

## Science, analysis, media, education
- https://github.com/k-dense-ai/scientific-agent-skills — scientific skills, per-skill dependencies.
- https://github.com/ai4s-research/open-science — Open Science Desktop (not OSF).
- https://github.com/joelrkohlman/instructional-design — community education skill.
- https://www.remotion.dev/docs/ai/skills — official Remotion skills.
- https://www.blender.org/lab/mcp-server/ — Blender official MCP and explicit security warning.
- https://agentskills.legal/docs — third-party legal skills.

## Research gaps
1. Did not install, authenticate or launch Claude Desktop / Cowork / Claude Code on user's machines.
2. Did not validate each upstream repository release/version or every advertised skill name at execution time; use upstream docs and pin reviewed commits.
3. Didn't create new MCP bridges; existing LAN connectivity (including Playwright) requires real endpoint inspection and smoke testing.
4. No guarantee a skill installed under Claude Code is usable from ordinary Claude Desktop chat; use supported upload only if compatible.
5. No legal, financial, safety or scientific expert signoff; high stakes require human qualifications.
6. Source lists are intentionally focused on well-documented primary options rather than an exhaustive census of the internet.
