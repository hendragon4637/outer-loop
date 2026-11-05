# AI Device Human Portal, Artifact Catalog, and Independent Application Hosting — v1

Status: **implemented private pilot + contract**. Deployment remains operator-controlled and no consequential user application is authorized by this PR.
Prerequisite: complete and report Bridge Task 007 (capability infrastructure).
Integrated baseline: Task 007 merge `ebfd5ddc59073987f8a5e1d640ec6d92c2537bc9`.

## Purpose and ownership

The Ubuntu AI device becomes **headless-first**, not headless-only. The user primarily works on Windows/Mac and opens one LAN/private-network human entry point. Claude Desktop remains Principal for factory work. Applications published from the factory must operate independently of Claude and factory jobs. Human administration, artifact retrieval, and production deployments are separate trust boundaries.

| Domain | Authority | Existing or candidate tooling |
| --- | --- | --- |
| Human starting page | Human navigation, not root administration | Homepage; existing dashboard as alternative |
| Host management | Explicit human/admin actions | Cockpit; keep SSH and local recovery |
| Application runtime | Independently managed service and durable data | Existing Docker Compose first; Coolify isolated pilot |
| Reverse proxy | Existing route owner | Nginx Proxy Manager; avoid 80/443 takeover |
| Source artifacts | Canonical source and skill revisions | Git/Gitea |
| Binary artifacts | Canonical versioned objects | MinIO |
| Evaluation | Authoritative append-only assessment and approval | FIES |
| Data governance | Dataset/lineage metadata | Existing OpenMetadata |
| Human asset browsing | Optional curated file-centric interface | ResourceSpace only after gap evaluation |
| Advanced retrieval | Optional indexes, never evidence authorities | Chroma and Neo4j |
| Emergency GUI | Restricted exception path | Existing desktop / SSH; Guacamole only if proven necessary |

**A single portal is one entry point, not one application that replaces every service UI.** Avoid introducing a second reverse proxy, duplicate storage, competing factory Principal, or unreviewed general shell execution surface.

## Design invariants

1. No software produced by the factory may silently become an application running for the human.
2. A cataloged artifact, a reviewed artifact, an approved-for-reuse artifact, and a deployment-approved application have distinct meanings.
3. Binary bytes live at immutable digest/versioned object references; code/skills at pinned commits. MinIO/Git remain canonical where applicable.
4. FIES references point to existing evidence; do not copy or rewrite sealed evidence to create catalog entries.
5. Catalog metadata is not proof of FIES assessment or human consent. Verify references at the source of truth.
6. Tool capability, license and client availability require real verification, not registry membership alone.
7. Only designated deployment operators/platforms can execute a separately approved deployment handoff.
8. A factory build workspace must not be reused as a hosted application's writable production directory.
9. An application deployed for human use must survive factory pauses, failures, new model limits and Claude Desktop closure.
10. All administrative interfaces stay on private/LAN/VPN routing with authentication. Never place Docker socket or sudo behind a casual portal link.
11. Existing Ubuntu Desktop can remain installed as fallback; do not reinstall OS or disable access without independent recovery.
12. Record resource budgets, data backups, deployment revision and rollback evidence before switching traffic.

## Code boundary delivered by this PR

`outer_loop/artifact_publication.py` implements optional, side-effect-free validators:

- `validate_artifact(record)`: descriptor schema v1; pinned SHA-256 source digest; safe canonical URI shape; kind, lineage, evidence references, license and reuse state.
- `validate_deployment_handoff(handoff, artifact)`: matching digest, approved application status, required FIES reference, separate artifact and deployment approval references, configured target identifier, approved external executor name and rollback reference.

Neither function calls Docker, writes FIES, approves requests, authenticates principals, fetches files, dereferences remote URLs or creates deployments. These functions are not deployment authorization **until** an implementation verifies the supplied approval and evidence identifiers against authenticated existing authorities. Do not expose them as mutating MCP endpoints without that reconciliation.

The format can be mapped to RO-Crate metadata later, but this compact contract does not assert RO-Crate compliance.

## Staged AI-device pilot

### Phase 0 — Reconcile Task 007
- Audit Task 007 branches/PRs/installed tools, service health, existing routes and residual blockers.
- Confirm current deployment SHA and clean baseline. Do not overwrite Task 007 changes or unmerged production work.
- Record memory, CPU, disk, Docker networks, exposed ports, available backup, and running services.

### Phase 1 — Human entry point
- Compare existing factory dashboard and Homepage for a unified start page; prefer existing software if adequate.
- Add a private authenticated portal only if it improves usability; link to factory, FIES/artifact views, Gitea, MinIO, OpenMetadata, app URLs, and separately restricted admin tools.
- Use existing Nginx Proxy Manager. Confirm portal availability from a normal human device and that administrative links do not bypass authentication.
- Do not give the portal a privileged Docker socket. If a widget needs Docker metadata, use a restricted read-only mechanism.

### Phase 2 — Host operations and emergency access
- Pilot Cockpit for status, services, logs and terminal with real user authentication.
- Preserve a tested SSH recovery route and local display fallback.
- Only consider Guacamole after documenting a real GUI-only use case. Do not expose a shared host desktop by default.
- No automatic desktop removal, OS migration, or blanket service shutdown.

### Phase 3 — Standalone application hosting
- Deploy a **disposable** sample application independent of factory state (persistent data fixture, HTTP health endpoint, logs).
- Compare native Compose/systemd against Coolify in isolation; avoid deploying Coolify's default proxy on occupied 80/443.
- Demonstrate start/stop/restart, internal DNS/route, backup of writable data, version pinning, upgrade and rollback.
- Limit app CPU/memory/storage and isolate app secrets from factory credentials.
- Do not deploy an actual factory result to human-use production without distinct owner approval.

### Phase 4 — Artifact retrieval, metadata and human access
- Pick a real non-sensitive existing Git/MinIO/FIES artifact as read-only test fixture.
- Verify pinned source references, digest integrity, its FIES evaluation or explicit *unevaluated* state.
- Test human browsing (existing Gitea/MinIO/OpenMetadata UI) and Claude Desktop read-only discovery using documented MCP/API clients.
- Compare OpenMetadata native data-asset coverage with optional ResourceSpace for non-data artifacts. Do not duplicate authoritative object storage without an explicit purpose.
- Catalog operations should initially be read-only for the Principal: search, inspect, evidence lookup and authorized retrieval.
- Optional RO-Crate packaging can be tested, but use the upstream schema and validators rather than asserting compliance by naming.

### Phase 5 — Publication and deployment handoff integration (separate PR if needed)
- Add minimal integration from existing factory artifact events only after the pilot passes.
- Reuse schema v1 validators, expand with evidence-backed lifecycle receipts and safe registry storage only as required.
- New publishing hooks must be opt-in and not mutate old FIES events.
- Bind **two separate authorizations**: approval to reuse an artifact and approval to deploy it for human use.
- Verify real approval and evidence IDs against existing authenticated stores; do not trust client-provided strings.
- Hand off deployment to existing approved operators/hosting tools; keep factory MCP free of a new arbitrary command executor.
- Record release commit/digest, app runtime, route, health checks, owner approval and rollback receipts.

### Phase 6 — Reproducible delivery
- Commit Compose/service snippets, templates, version pins, backup/rollback notes and automated smoke tests to reviewable PRs.
- Use separate branches for infrastructure vs factory logic if it reduces review risk.
- Do not merge protected master, expose internet listeners or deploy consequential applications without owner consent.

## Acceptance matrix

| Demonstration | Required proof |
| --- | --- |
| Portal | Same URL exposes useful links and service statuses; admin operations still require separate login |
| Device | Browser-based read-only status + authorized terminal; SSH fallback remains functional |
| Standalone app | Healthy when factory service is stopped in a disposable test; data persists restart |
| Reverse proxy | Existing routes work; no port conflict or accidental public exposure |
| Artifact | User can inspect exact artifact version; hash matches canonical bytes |
| Claude | Real client discovers artifact and verified evidence, or gap accurately reported |
| FIES | Historical records unchanged and source-backed evaluation visible |
| Governance | Unapproved/deprecated artifacts cannot request deployment via v1 contract |
| Deployment | Explicit approval, rollout evidence and reversible sample deployment |
| Recovery | Backups tested by restoration of a disposable app fixture |
| Performance | Baseline and post-deployment CPU/RAM/disk observations |
| Source | All config documented; exact pinned versions and no credentials in Git |

## Explicit exclusions

No custom dashboard UI, no new orchestrator or memory database, no blanket migration into Coolify, no Docker socket exposure through Homepage, no automatic skill activation, no automatic app deployment from factory promotion, no production-data mutation, no loss of original Ubuntu fallback, and no false Claude-client compatibility assertions.

## Pilot outcome required

Deliver a factual report with installed/reused/deferred components, exact versions, service topology, reachable private addresses (redact secrets), tests/metrics, GitHub PRs, integration gaps and rollback. If ResourceSpace/Coolify/Guacamole is not justified, document the rejection and continue with simpler existing alternatives.

## Candidate references to verify at execution time

- Homepage: https://gethomepage.dev/
- Cockpit: https://cockpit-project.org/
- Coolify: https://coolify.io/docs/
- Portainer: https://docs.portainer.io/
- Apache Guacamole: https://guacamole.apache.org/
- OpenMetadata: https://docs.open-metadata.org/
- ResourceSpace: https://www.resourcespace.com/
- MinIO: https://min.io/
- RO-Crate: https://www.researchobject.org/ro-crate/
- SLSA: https://slsa.dev/
- OCI artifacts/ORAS: https://oras.land/

These are upstream project/documentation pointers, not version pins, audit findings or confirmation that every feature exists in the local installation.

## Implemented pilot outcome (2026-11-05)

The minimal adopted path is two loopback-only user systemd services: an
authenticated navigation portal and a disposable sample application. Humans use
the existing SSH trust boundary for local forwarding. No Docker socket, new LAN
listener, reverse proxy, public route or embedded credential is introduced.
The sample app has a separate writable data directory and enforced 96 MiB memory,
zero-swap, 50% CPU and 64-task caps. Upgrade, rollback and data restoration were
verified. Coolify, ResourceSpace, Guacamole, Homepage and Cockpit were deferred:
existing services plus SSH cover the demonstrated need without their additional
privilege, storage or resource cost.

Artifact contract validation is never authorization. It returns an explicit
`unverified` status until `reconcile_deployment_handoff` receives canonical
digests, FIES references and two distinct authenticated approval actors from
trusted adapters. No mutating MCP deployment tool was added.
