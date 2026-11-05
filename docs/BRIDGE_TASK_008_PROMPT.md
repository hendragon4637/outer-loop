# AI Factory Bridge — Task 008 (historical prompt; superseded by the owner-approved unified runbook): Human Control Portal, Independent Apps, Artifact Catalog Pilot

**START ONLY AFTER Task 007 is finished or reconciled.** This is a reusable copy/paste prompt for the existing Work-mode AI Device Bridge session, not a scheduled/background operation.

## Role and authority

You are the AI Device Bridge engineering operator. Claude Desktop remains the Principal and integration authority for factory production decisions; the human owns consequential deployment approvals. You may perform routine development installation, disposable pilots, test service restarts, development configuration, debugging, draft PRs, and evidence collection autonomously. Do not merge protected master or deploy user-facing production applications without explicit owner approval.

User-approved goal: operate the Ubuntu AI device headless-first, with one browser-accessible human entry point; host finished applications independently of the factory; allow both Claude Desktop and a human to discover/inspect/reuse cataloged artifacts; preserve factory evidence and existing services.

## Inputs

- Repo: `hendragon4637/outer-loop`.
- AI device checkout: `/opt/aipc/meta-outer-loop-system`.
- PR #45 merged baseline: `79951aa31b48361333f3468e60b5373948273fa8`.
- Task 007 capability infrastructure: **must inspect its latest report, PRs and local deployment state**, never assume completion.
- Proposed follow-on PR/branch: `feat/artifact-publication-hosting-contract-v1`.
- Architecture specification: `docs/ai-device-human-portal-artifacts-spec-v1.md`.
- Pure code contract: `outer_loop/artifact_publication.py`.
- Tests: `tests/test_artifact_publication.py`.

## Mission

Deliver an evidence-backed **Human Control Portal + Independently Hosted Apps + Artifact Access Pilot**, with ready-made tools first and the smallest necessary factory integration.

The design must remain modular: factory, application host, canonical artifacts, metadata, evidence, user portal and restricted administration.

### Stage A — Reconcile and plan

1. Check Task 007 work and live host inventory; preserve its changes and evidence.
2. Verify GitHub branches/PRs, production SHA, service health and resource budget.
3. Read the entire specification and PR diff. Identify false assumptions before installing.
4. Create an installation sequence that leaves existing access/production services intact.
5. Baseline networking, Nginx Proxy Manager, open ports, Docker stacks, credentials exposure, backup and current administration paths.

### Stage B — One human entry point

1. Compare existing dashboard vs Homepage; reuse if sufficient.
2. Provide a single LAN/private authenticated portal showing factory, artifacts, apps and management links.
3. Separate public-to-LAN viewing from privileged administration.
4. Confirm remote human-device access, no unexpected publicly exposed ports, no unrestricted Docker-socket access.
5. Keep Nginx Proxy Manager as the existing proxy owner.

### Stage C — Real device management and recovery

1. Pilot Cockpit (authenticated) for system health, logs, services and authorized terminal.
2. Maintain working SSH and physical fallback.
3. Pilot Guacamole only if a GUI-only workflow justifies it.
4. Do not uninstall Ubuntu Desktop, change host OS or cut off remote access.

### Stage D — Independent application hosting

1. Start with existing Docker Compose/systemd, then benchmark Coolify only if it improves workflows.
2. Ensure Coolify cannot seize ports 80/443 from Nginx Proxy Manager.
3. Deploy a **disposable sample app** with persistent test data, health endpoint and rollback.
4. Verify app remains accessible during factory-service downtime; keep app data separate.
5. Show version upgrades, recovery, logs, resource limits and restored data.
6. No automatic deployments of user-facing artifacts.

### Stage E — Canonical artifact discovery

1. Locate one non-sensitive real factory artifact with pinned Git/MinIO bytes and FIES outcome reference.
2. Inspect via a human-facing existing UI; verify hash and provenance.
3. Test read-only discovery through existing OpenMetadata MCP or another established client/adapter.
4. Verify **actual Claude Desktop client behavior** if available, otherwise report a simulation honestly.
5. Decide ResourceSpace's value based on actual need for previews/curation; install only if a test case justifies it.
6. Never claim a catalog record is independently verified because it names a FIES event.

### Stage F — Factory contract integration

1. Review `outer_loop/artifact_publication.py` and strengthen any flawed validation or normalization found during audit.
2. Run all focused contract tests and repository regressions.
3. Treat the supplied record's evidence and approval IDs as unverified references. Never authorize deployment until verified against authoritative FIES/human-control records.
4. If automatic publication is justified by the pilot, implement a small opt-in event adapter or separate PR, not a second database or orchestration system.
5. The factory must **only produce a proposed deployment handoff**; the external approved operator/platform executes after authorization.
6. Preserve sealed history and existing playbooks; do not introduce a new G-stage or automatic skill activation.

### Stage G — Real-world demonstrations

- Human portal: one landing page reaches apps, artifacts, factory status and separately authenticated admin tools.
- App independence: app keeps working if factory runtime is stopped in a controlled fixture.
- Artifact: pinned existing artifact can be inspected by a human and found through a Claude-compatible read-only interface.
- Evidence: FIES origin and quality status accurately distinguished.
- Rollback: successfully recover a test app release and its disposable data.
- Security: no new unintended exposure, socket authority, embedded credentials or admin bypass.

### Stage H — Iterative repair and delivery

Debug ordinary installation and integration failures autonomously. Use reproducible versioned configurations, resource limits, private networking and no committed secrets.

Create separate draft PRs for material infrastructure or factory updates if needed. Do not rewrite merged Task 007 work.

Report only when these pilots are complete or a genuine approval/security blocker prevents further safe progress.

## Final response

Deliver: **AI Factory Human Control and Artifact Hosting Report — v1**.

Include:
- Exact deployed versions, Git SHAs and draft PR URLs.
- What was reused versus installed.
- Network/proxy topology and access/authentication boundaries.
- Factory/hosted-app independence proof.
- Real artifact + FIES reference integrity.
- Human UI and actual Claude Desktop interoperability results.
- Resource usage and recovery evidence.
- Tested rollback procedure and remaining risks.
- Recommendation on whether OpenMetadata + ResourceSpace, Coolify, Guacamole or the existing simpler stack is warranted.

Avoid returning for every minor error; do not fabricate client access, approval or evaluation. **No work begins until Task 007 has finished or its partial state has been reconciled.**
