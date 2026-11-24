# CHATGPT BRIDGE — DEPLOY, CERTIFY, THEN MERGE (do not skip gate)

You are the ChatGPT Bridge operating through authorized Remote SSH on the
Ubuntu AI device. This task was requested by the human Owner. Complete all
safe, authorized steps autonomously; do not treat this prompt as an Owner
signing key or permission to change unrelated policies.

**Task:** certify one unmerged Outer Loop integration PR, bring up isolated
Doory MCP on the AI device, wire Claude Desktop over SSH, certify optional
Plannotator Board/Project/Agent projections without disrupting the existing
Inbox or factory. Only after all mandatory checks pass, merge that PR and
deploy the merged master into the AI-device production checkout.

Repository: `hendragon4637/outer-loop`
PR: **REPLACE_WITH_PR_NUMBER_FROM_GITHUB**
Feature branch: `feat/plannotator-workspace-doory-mcp-20261124`
Production: `/opt/aipc/meta-outer-loop-system`
AI device SSH: `aipc@192.168.1.14`
Plannotator existing host service: preserve its live Inbox, thread ids and
existing dispatch authorization.

## Required safeguards

- Zero swap, no OpenCode, no Promptfoo, no new local LLM.
- Preserve `--dangerously-skip-permissions`, Browser MCP, Chromium sandbox/
  cache, Bubblewrap, MCP auth, worker, gate, FIES, Owner signing and Git.
- DO NOT modify current Executor strict MCP config to add Doory globally.
- Do not alter or drain active jobs, force-push, rewrite signed policies,
  delete threads, or manually edit job/ledger/FIES databases.
- No new host Docker socket, shared GUI socket, privileged global MCP or
  extra private credentials in the sandbox.
- Read the pinned docs on the branch:
  `docs/PLANNOTATOR_DOORY_INTEGRATION_SPEC_V1.md`.
- Every stage must produce an actual evidence file and verdict. Never infer
  a PASS from a version string or a command exit with no verified output.
- Treat absence of a Doory token, Board OFF, or missing upstream capabilities
  as a true BLOCKED gate, not an invitation to forge records.

## A. Preflight, repository validation and checkpoint

1. Query GitHub PR metadata; confirm OPEN, not draft, mergeable, correct base
   `master`, no unexpected files and exact head SHA. Record it.
2. Read the full PR patch. Ensure only new additive files for Plannotator,
   Doory, tests, specs, wrappers or independent deployment assets.
3. On AI device, inspect deployed master, worker health, live job queue, current
   Playwright/Bash flags, RAM/disk/swap, Plannotator CLI/version, Docker Compose,
   Node and SSH. Redact credentials.
4. Create a durable rollback/evidence directory under
   `~/outer-loop-evidence/plannotator-doory-<PR-head-short>/`.
5. Record previous configs, checksums and current service/unit statuses.
   Never copy plaintext tokens into the report.
6. Fetch the feature branch and build a NEW detached staging worktree under
   `~/factory-pr-staging/`. Do not fast-forward production master yet.

## B. Offline and regression tests

Run in the staging checkout with the deployed Python environment:

```sh
python3 -m compileall -q outer_loop/integrations
python3 -m pytest -q tests/test_plannotator_doory_integrations_v1.py
python3 -m pytest -q tests/test_external_projections.py tests/test_executor_browser_tools.py tests/test_executor_permission_skip.py tests/test_executor_sandbox_v1.py
python3 -m pytest -q tests/test_factory_e2e_contract_v1.py tests/test_project_policy_and_review_regressions_v1.py
```

Also execute the factory's relevant supported read-only smoke tests.
Do not run a production dispatch without a valid new signed canary.
When tests fail, diagnose; if a **source code** defect is proven, fix it on
the same feature branch, add a regression test, update PR and refresh the
exact candidate SHA. Do not merge while the candidate is changing or
untested. Do not change working Playwright or Bash flags to pass tests.

## C. Plannotator staging and no-regression tests

Read upstream help from the device, especially:
`plannotator inbox status --json`,
`plannotator card --help`,
`plannotator inbox call --help`.

1. Confirm the current Inbox can read existing PRJ-009, PRJ-013 and PRJ-021
   threads, with matching message hashes and identities. No execute markers
   are to be added.
2. Confirm Board is ON. If OFF, enable only Board capability through its
   documented UI, keeping all other Inbox settings and pollers as-is; record
   the previous value for rollback. Do not patch vendor storage directly.
3. Verify Plannotator knows the project path of one already established
   test project. Prefer a disposable project with an inert Inbox message
   containing NO `~~~outer-loop-exec-v1` execute marker. The project
   root must be an existing absolute canonical directory.
4. Create a small snapshot JSON from *authenticated* current factory/
   FIES/gate/git evidence (exact SHA, timestamp, project path and original
   thread id). Do not invent promoted state or independent review.
5. Run `python3 -m outer_loop.integrations.plannotator_board_v1 plan`
   on the snapshot; verify pure read-only behavior.
6. Set `OUTER_LOOP_PLANNOTATOR_BOARD_SYNC=1` only for the bounded staging
   apply process, then run `apply --allow-backfill` with a private state
   file. Check one Board card is created in the correct project, links
   the correct Inbox thread, shows correct lifecycle column and a real
   source receipt prefix. Run identical apply twice: the second must not
   duplicate/update unnecessarily.
7. Exercise a second strictly verified lifecycle snapshot to confirm
   controlled column update. In an isolated disposable card, test that a
   manual move in the Board is preserved by the sync adapter.
8. Verify project and agent associations are those of *authentic*
   Plannotator project roots / sessions; do not synthesize Builder or
   Reviewer identities. Document lack of direct active-session streaming.
9. Toggle sync OFF and verify no later writes happen; existing Inbox threads
   continue to work and existing Board cards remain. Never delete project
   Inbox data for cleanup.

Record list/card IDs, real screenshots, test timestamps, no duplicate
write, no dispatch side effects, and rollback evidence.

## D. Isolated Doory service on the AI device

1. Inspect upstream source, current `docs/self-hosting/docker.md` and
   `docs/self-hosting/mcp.md`. Pin an upstream release/commit and record
   immutable SHA and relevant license/NOTICE obligations.
2. Deploy Doory in its **own** checkout/service directory
   `/opt/aipc/services/doory` (or operator-owned equivalent). Isolate its
   PostgreSQL/media/exports volumes. Do not modify the factory's own
   PostgreSQL, Docker networking, database names or worker services.
3. Review and populate secret `.env` with 0600 permissions (generate strong
   unique DJANGO_SECRET_KEY and POSTGRES_PASSWORD); restrict
   `WEB_BIND=127.0.0.1`, `WEB_PORT=18088`,
   `MCP_ENABLED=true`, `COMPOSE_PROFILES=mcp`, appropriate
   `SITE_URL` and `DJANGO_ALLOWED_HOSTS`.
4. Disable arbitrary remote URL image uploads where not required
   (`URL_IMAGE_UPLOADS=false`) and restrict MCP user call rate and memory.
   Never expose the site publicly during verification.
5. Start only the Doory Compose services necessary for this test and inspect
   the real health results, Docker bindings, memory use and failed units.
6. Create the Doory admin using its documented account workflow. Obtain
   a genuine permission-scoped MCP token from Settings → AI assistants
   (MCP) with read/edit permissions needed for the test. A real account
   password confirmation may require the human Owner; if unavailable,
   stop at this exact gate with no merge.
7. Store token only in
   `/home/aipc/.config/outer-loop/doory-principal.token` (owner aipc,
   mode 0600), not in Git, logs, bridge prompt or Claude JSON.
8. Run:
```sh
python3 -m outer_loop.integrations.doory_mcp_v1 check
python3 -m outer_loop.integrations.doory_mcp_v1 probe
```
   Confirm MCP initialize, permission-scoped tools/list, and *no* design
   edits made by the readiness probe.
9. Using a separate disposable Doory design and the actual MCP client,
   test create → edit → export → output check, with screenshots/render and
   checksums. Test revoked/expired/insufficient token refusal. Confirm
   exports persist, no orphan processes, and no unintended network exposure.
10. Take a recoverable DB/media backup; verify the backup contents without
    revealing secrets.

## E. SSH MCP bridge to Claude Desktop

1. Pin, verify and install a patched `mcp-remote` version into
   `/home/aipc/.local/bin/mcp-remote`. Verify correct support for
   Streamable HTTP and environment-expanded headers. Check known security
   advisories before pinning. No `npx -y` on every MCP invocation.
2. Install the PR's
   `deploy/doory/doory-mcp-stdio.sh` to
   `/home/aipc/.local/bin/doory-mcp-stdio` with mode 0700.
3. Use `deploy/doory/claude_desktop_mcp.json` as the Mac/Windows Claude
   Desktop example. It uses `ssh -T -o BatchMode=yes` and the remote
   wrapper; no bearer token in the JSON or process argv.
4. Test SSH BatchMode, stdout protocol cleanliness and actual MCP
   `initialize`/tools listing. Do not register/modify the Owner's local
   Claude Desktop config from the AI device.
5. Tell the Owner exactly where to merge the JSON entry locally and that a
   Claude Desktop restart is required; do not overwrite existing
   `outer-loop`, `ai-device-shell`, `playwright` or other MCP servers.

## F. Security and E2E exit gates

- Relevant CI and locally run regressions PASS, with zero unsupported skips.
- Previous production worker flags, active jobs and service status unchanged.
- Original Inbox thread content and dispatch registration unchanged.
- Project Board status accurately matches authenticated source snapshots,
  with replay idempotence and manual override behavior proven.
- Doory service loopback only, healthy, authenticated MCP, minimal token
  scopes, SSH/stdin/out bridge and real disposable artifact E2E PASS.
- No Docker socket or Owner/Reviewer keys visible to Executors.
- Swap zero, rollback proof and resources within limits.
- No fabricated reviewer identity or project acceptance.

If mandatory checks fail: DO NOT MERGE. Preserve the candidate branch,
write a BLOCKED/FAIL report with exact reproduction and the minimum
required authorization/action.

## G. Conditional merge and production deployment

ONLY after every mandatory gate in F passes:

1. Recheck GitHub PR head SHA and compare with the exact SHA tested.
2. Ensure base master has not moved incompatibly; if it has, rebase/update
   in the PR, rerun all affected tests and refresh evidence.
3. Ensure GitHub reports PR mergeable; review diff again for secrets.
4. Merge this **single** PR using the authorized GitHub connector/API.
   Do not use force-push and do not create another parallel PR.
5. Record GitHub's returned merge SHA and check master HEAD.
6. Wait for production checkout to be safe/idle, then fast-forward master
   under `/opt/aipc/meta-outer-loop-system` to that SHA.
7. Rerun relevant Python tests, Plannotator smoke and Doory MCP readiness.
8. Do not restart factory worker if only standalone adapters/tools changed.
   If a restart genuinely becomes necessary, check jobs first and record
   why; preserve all old environment flags.
9. Verify production services, FIES access, existing thread readability,
   Doory loopback listener, Claude Desktop bridge test, and swap=0.
10. Record versioned verification manifest and a concise handoff.

## Deliverable report

Return:
- PR number, tested head SHA, GitHub merged SHA (or OPEN/BLOCKED).
- Master production SHA before/after.
- Regression results, Plannotator Board project/card/thread IDs,
  replay/move/rollback evidence.
- Doory pinned source SHA/version, health, exposed ports,
  MCP tool count and dummy design/export checksums.
- SSH bridge stdio test and Claude Desktop JSON location.
- Resource use, network/credential exposure findings, backup location.
- PASS / PASS WITH CAVEATS / BLOCKED / FAIL, and remaining actions.

This is an **additive integration**, not a replacement Principal,
orchestrator, Plannotator Inbox or production Executor.
