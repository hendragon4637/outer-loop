# Sandboxed Executor browser and development toolchain (opt-in)

This adds a browser-testing capability to the **existing** Claude Code Executor.
It does not replace Outer Loop's dispatch, signed policies, frozen tests, or
review and promotion gates.

## Architecture

- The existing Bubblewrap Executor still exposes /usr read-only, the pinned
  Node toolchain read-only, Git, Python, Bash, and the assigned worktree.
- When `OUTER_LOOP_EXECUTOR_BROWSER=1`, the launcher writes a **generated**
  MCP file containing only a local Playwright server. Claude launches with
  `--mcp-config <generated-file> --strict-mcp-config`.
- Chromium is read-only mounted **only** from
  `/home/aipc/.cache/ms-playwright`; its transient profile and screenshots
  live in the sandbox's tmpfs HOME and project worktree respectively.
- The host's `~/.claude.json`, SSH keys, reviewer/Owner tokens, factory home,
  and other project worktrees remain invisible.
- `--dangerously-skip-permissions` from PR #138 is a **separate opt-in**.
  Keep `OUTER_LOOP_EXECUTOR_SANDBOX=1` for both features.

## AI-device preparation

Complete these steps on the AI device; do not assume paths or browser behavior
work before verifying them.

1. Inspect effective user worker environment and active jobs.
2. Install `@playwright/mcp` in the **mounted pinned Node prefix** (global
   npm install against that Node version), so `command -v playwright-mcp`
   resolves inside the existing mounted Node installation. Use a recorded,
   pinned package version for reproducibility.
3. Install the matching Playwright Chromium in
   `/home/aipc/.cache/ms-playwright` and confirm the browser binary works.
   Do not mount global `~/.claude.json`.
4. Use an existing secure service environment file to opt in:
   `OUTER_LOOP_EXECUTOR_BROWSER=1`, `OUTER_LOOP_EXECUTOR_SANDBOX=1`.
   Optionally retain `OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS=1`.
5. Restart **only** the worker after no jobs are active; verify env and isolation.
6. Run `python3 -m pytest -q tests/test_executor_browser_tools.py
   tests/test_executor_sandbox_v1.py tests/test_executor_permission_skip.py`.

## Runtime browser launch caveat

First try the default Chromium sandbox (no extra flag). If nested user
namespaces prevent Chromium from launching inside Bubblewrap, the optional
`OUTER_LOOP_EXECUTOR_CHROMIUM_NO_SANDBOX=1` adds Playwright MCP
`--no-sandbox`. Only do this after verifying the outer Bubblewrap boundary
still denies credential and host files.

## E2E verification

Use an isolated **authorized** canary job, not direct Executor enqueue outside
policy. Have Claude open a local HTML test page, take a screenshot, and save
evidence in `.executor-runtime/evidence/`. Inspect the Claude init event to
confirm the `playwright` MCP started without `mcp_server_errors`. Test that
the screenshot exists, records an accurate visual result, and is published
and rendered in the correct Plannotator thread.

Run negative checks proving forbidden host credentials, global MCP settings,
and unrelated projects remain invisible. Never infer independence from
successful browser launch alone.

## Security and scope

The browser runs with the Executor's shared network namespace. In particular,
this feature **does not** implement policy-specific egress or localhost network
segmentation. Only enable it for projects whose signed policy permits the
required browser/network access, and treat unapproved outbound traffic as
prohibited. Browser-accessible loopback services require separate enforcement.

This capability does **not** repair PRJ-013's quota-stop canonical retry gap.
Return control to the Principal for policy-compliant continuation after deployment.
