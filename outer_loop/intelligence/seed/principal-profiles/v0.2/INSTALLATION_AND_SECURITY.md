# Installation and security: no fabricated integrations

## Claude Desktop (human machine)
1. Update Claude Desktop. Open Settings > Desktop app > Manage Extensions (or the equivalent current UI). Use Browse Extensions for reviewed bundles; read requested permissions before install. Official guide: https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop
2. For a tool not offered as extension, use its **own publisher's documented Claude Desktop instructions**. Do not paste a Claude Code command into Claude Desktop and assume it works.
3. Verify tool visibility in the conversation's connectors/tools menu; execute a read-only smoke test. Save successful version, config location, authorization scope and a screenshot/log to the local deployment record.
4. Enable write operations only for a stated project. Document rollback/disconnect and expiration/credential rotation.
5. Install MCPs one domain at a time; no blanket MCP bundle across 12 profiles.

## Example: verified Microsoft Playwright MCP
Publisher documentation: https://github.com/microsoft/playwright-mcp and https://github.com/microsoft/playwright/blob/main/docs/src/getting-started-mcp.md . Requirements: Node.js 20+ if started through npx; installation can use existing package `@playwright/mcp@latest` per publisher instructions. Prefer isolated browser context. Do not enable `--allow-unrestricted-file-access`; no authenticated personal browser profile for unattended probes.

## Example: Figma official MCP
Remote hosted endpoint documented by Figma: `https://mcp.figma.com/mcp`; use Figma's connector/client instructions instead of inventing JSON. Remote can write with appropriate Figma seat and permission. Desktop endpoint `http://127.0.0.1:3845/mcp` exists only when Figma desktop MCP is explicitly enabled. Details: https://developers.figma.com/docs/figma-mcp-server/ . Figma lists Claude Desktop as supported in its catalog; plan and feature availability should be confirmed.

## Example: GitHub official MCP
Official repository: https://github.com/github/github-mcp-server . Choose publisher-documented local or remote install, use an account with least-privilege repository scope. Initially no delete/release/workflow triggering. Protect main branches at GitHub. Do not invent an API transport or generic token broad scopes.

## Existing tools ≠ MCP
Open Science Desktop (`osd`), FreeCAD, Blender, FFmpeg, Camunda Modeler, LibreOffice and APIs such as FRED/OpenAlex/EDGAR are not automatically MCP servers. Use their existing UIs, CLIs and APIs separately unless a specific published connector is independently installed and tested. Community MCPs are marked as such.

## Tool identity check
Before installation capture publisher, repo URL, latest stable release, checksum/signature where available, license, dependencies, network/data access, known permissions, runtime version, vulnerability scan and disconnect plan.

## Ubuntu boundary
Ubuntu runs persistent services, approved worker runtimes and storage. Principal profiles on Claude Desktop do not authorize modifications to Ubuntu. Provisioning requires the factory's separate restricted, human-steered MCP→SSH path and host-side allowlisted operations. Existing scripts must be tested on the actual machines.
