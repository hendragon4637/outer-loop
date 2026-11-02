# Outer Loop deployment and stack guide

This guide separates software that belongs on each device from code-level capabilities. The repository is a local-first control plane; it is not a cloud service by default.

## Operating model

- **Inner Loop** owns plan → implement → verify → repair → repeat → automatic promotion. Promotion is allowed only after the configured acceptance/evidence checks pass. It records the promoted commit SHA.
- **Outer Loop** audits the promoted SHA independently: quality, regressions, policy compliance, judge calibration, operational health, lessons and trend analysis. Outer Loop may flag, pause future work, request remediation or recommend rollback. It must not insert a human approval gate into every successful Inner Loop promotion.
- Human approval remains appropriate for changing factory policy, changing production infrastructure, publishing/releasing externally, deleting data, and changing security boundaries.

## Device placement

### Ubuntu AI device — always-on control plane

Install:
- Ubuntu Server/Desktop LTS, updates, SSH, Git, Docker Engine + Compose plugin.
- Python 3.11+ (use the version pinned by requirements), `venv`, build tools.
- Outer Loop repository and its `.env`; run MCP/API/scheduler services here.
- SQLite databases initially (WAL migration included); keep backups on a separate disk or remote backup target. PostgreSQL is a later migration, not a prerequisite for this codebase.
- OpenCode only if you intentionally use its separately authorized provider credentials. Do not inject Claude Pro/Max subscription credentials into OpenCode.
- systemd units for the MCP server and scheduler; use a dedicated unprivileged service account and persistent working directory.
- Optional later: Temporal server + Python worker when durable workflow recovery is implemented; Prometheus/Grafana/Langfuse only when their operational overhead is justified.

Network:
- Keep MCP HTTP bound to localhost or a private Tailscale/WireGuard interface. Never expose it directly to the public internet.
- Use SSH keys or a private VPN between Ubuntu and human devices. Human devices make outbound connections to Ubuntu; do not open inbound worker ports on Windows/Mac.
- Use a firewall allowlist. Back up the Outer Loop base directory, SQLite DBs, workspaces and configuration, excluding secrets from ordinary Git backups.

Suggested initial limits for a 32 GB Ubuntu host: WIP=1, sandbox memory=6G, max 3 runs/day, finite harness-minute and token budgets. Increase only after measuring memory, thermal behaviour and provider quotas.

### Windows device — interactive principal + optional worker

Install:
- Claude Desktop; configure its MCP connector to the Ubuntu Outer Loop MCP endpoint through the private VPN.
- WSL2 Ubuntu, Git, Python only if running the worker daemon, Node.js/Claude Code CLI if using that worker adapter.
- Authenticate Claude Code locally with the Claude subscription account. Verify `claude doctor`; ensure `ANTHROPIC_API_KEY` is not set if subscription usage is intended.
- Optional Gemini CLI only after confirming the current account/subscription entitlement and headless mode terms. Keep it disabled until a real local test succeeds.

Do not copy Claude/Gemini credential directories to Ubuntu. Keep worker token separate from the Claude Desktop MCP token. The worker should initiate outbound polling to Ubuntu.

### Mac device — interactive principal + optional worker

Install:
- Claude Desktop and the same private-network MCP connection.
- Xcode command line tools, Git, Python (if worker daemon), and Claude Code CLI.
- Authenticate locally; do not export subscription credentials to Ubuntu.
- Optional Gemini CLI only after entitlement/headless validation.

Run one worker job at a time initially. Ensure the Mac does not sleep while it is expected to work; otherwise Ubuntu should mark it unavailable and reassign only idempotent tasks.

### GitHub — canonical source of truth (target policy)

- Create a GitHub App with least-privilege repository permissions (Contents read/write; Metadata read; Pull requests only if required).
- Use short-lived installation tokens; never store tokens in remote URLs or commit them.
- GitHub is canonical. Gitea is a one-way mirror. Do not allow both remotes to independently accept authoritative promotion commits.
- Before switching existing projects, perform a one-time history/branch reconciliation and document which remote's master is authoritative. The current legacy mirror implementation pushes to both remotes and must be reconfigured before claiming this policy is enforced.

### Gitea — private mirror

- Install on Ubuntu or another always-on LAN host (not a worker laptop).
- Enable private repositories, SSH access, backups and webhook delivery.
- Configure one-way GitHub → Gitea mirroring. Treat Gitea as a clone/backup source, not the merge authority.
- Do not enable reverse push/promotion from Gitea unless explicitly designing a failover procedure.

## Runtime compatibility and subscription caveats

- Claude Code supports login through Claude Pro/Max subscriptions and `claude -p` noninteractive operation. Keep login on the device running the CLI and protect its home directory.
- Gemini CLI docs currently describe Google-account sign-in for AI Pro in some documentation, but Google's consumer Gemini Code Assist / Gemini CLI deprecation notice dated June 18, 2026 says Google AI Pro/Ultra consumer access to Gemini CLI was discontinued. Therefore do not design the factory around Gemini CLI + Google AI Pro without checking the current replacement product and its terms. Treat this adapter as optional/unavailable until verified.
- OpenCode is an independent runtime on Ubuntu; use API/provider credentials that are explicitly authorized for OpenCode. Do not reuse Claude subscription OAuth/session tokens.
- A subscription being usable interactively does not automatically grant unlimited unattended automation. Validate current plan limits, automation terms and CLI behavior before enabling a daemon.

## Human-device administration over LAN SSH

For direct Claude Desktop administration of the Ubuntu AI host, use `CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md`. It configures a local stdio MCP process on Windows/macOS that uses SSH over LAN to reach a restricted Ubuntu provisioning account. The account is forced to run a fixed-action MCP server; it is not a remote shell. Keep the provisioning identity separate from the long-running application service identity and from ordinary human SSH accounts. Do not expose SSH or MCP to the public internet.

The restricted provisioning actions install only baseline Ubuntu packages and optional R/scientific-computing OS dependencies. They do not install every domain application, configure a Git remote, or copy any model subscription credentials. Domain stacks are installed per mission after disk/RAM and security review.

## Bring-up order

1. Ubuntu: establish trusted SSH access and host-key verification. Optionally configure the restricted Claude Desktop LAN provisioning bridge using `CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md`.
2. Ubuntu: create the application service user, clone repository, install requirements in a venv, create base directory and `uploads/`, configure `.env`, migrate SQLite DBs with the supplied backup-first script.
3. Ubuntu: run the scenario suite, then start MCP in stdio locally for smoke tests. Only then enable HTTP behind VPN.
4. Ubuntu: install systemd service with restart policy, resource limits, log retention and backup timer. Do not enable unattended auto-start of coding jobs until sandbox verification passes.
5. Windows/Mac: configure Claude Desktop MCP using the LAN SSH guide; test read-only host inspection before approving package installation. Then configure the separate Outer Loop lifecycle MCP.
6. Windows/Mac: install worker daemon only after its adapter and identity protocol are implemented. Do not treat the current MCP client as a worker daemon.
7. Git: reconcile authority; switch to GitHub canonical + Gitea mirror with short-lived credentials. Verify a push, mirror, fetch and recovery test.
8. Run assisted pilot for at least two weeks. Review every promotion and Outer Loop audit finding. Only then increase WIP or enable selected unattended policies.

## Current implementation boundary

The code in this repository is an Outer Loop lifecycle/evaluation system with local OpenCode automation paths and MCP control. It does not yet include a production Windows/Mac worker daemon, a fully durable distributed queue, or a complete principal-session registry. Do not install Temporal merely because it is in a future architecture diagram; add it when workflow activities, retries, cancellation and recovery are implemented and tested.


## Goal convergence and domain maturity

See `GOAL_CONVERGENCE_DESIGN.md`. The code now includes versioned goal/specification primitives and a deterministic readiness assessment, plus starter domain/Principal catalogues. These are foundations, not a completed discovery workflow: persistent LangGraph discovery, autonomous investigation nodes, intent-audit integration and domain-specific evaluator packs remain follow-on work.

## Open Science Desktop (`ai4s-research/open-science`) — data science and research workbench

**Product identity (do not conflate):** In this factory, “Open Science” means the specific project [ai4s-research/open-science](https://github.com/ai4s-research/open-science), currently branded **Open Science Desktop** (formerly Open Science). It is a local-first, model-agnostic AI research workbench built around a Tauri desktop application, an isolated OpenCode sidecar, MCP, agent skills, notebooks, reproducible runs and artifact provenance. It is **not** the Open Science Framework (OSF), and it is not a generic name for Dataverse/Zenodo/Zotero or open-science practices.

### Intended role in this factory

Use Open Science Desktop as a **specialist workbench/runtime for data science, statistical analysis and scientific research**. It complements rather than replaces Outer Loop:

- Outer Loop owns goals/specifications, mission/task lifecycle, policy, independent audits and factory-level reporting.
- Inner Loop owns its existing build/verify/repair/promotion cycle.
- Open Science Desktop owns the research workbench experience: agent research sessions, notebooks, experiment execution, figures, reports, run records and research provenance within its workspace.
- The factory should retain links/IDs, immutable snapshots or hashes, and exported artifacts needed to audit a result. Do not assume an Open Science Desktop run record automatically becomes an Outer Loop audit record.

Use its bundled `ai4s-agent` / `ai4s-skills` workflows only after checking the installed release and skill-pack version. The upstream README describes research exploration, literature survey, experiment suite, paper writing and integrity auditing, plus first-party review skills and literature/data connectors. These are upstream capabilities, not proof that every domain pack or every workflow is production-grade. Treat generated papers, citations, statistics and conclusions as drafts requiring independent verification.

### Where to install it

- **Human Windows/macOS device:** install the signed/notarized macOS app or Windows per-user installer when the researcher needs the full interactive desktop, local browser profile, visual inspection and native app access. This is the best initial location for interactive use.
- **Ubuntu AI device:** optionally install the upstream headless `osd` server archive when you specifically need a persistent, headless research workbench on Ubuntu. The upstream project documents `osd server`, CLI access, SSH/Slurm/Modal/notebook-batch compute and a token-authenticated gateway. This is a separate service from Outer Loop; do not silently merge their databases, workspaces or credentials.
- **Do not install both desktop and headless instances into the same state/workspace by assumption.** Define ownership, workspace paths, backup, gateway binding, model credentials and concurrency first. Headless mode has documented limitations: local Jupyter kernels/native file dialogs and some desktop-client-written provenance/run-index behaviour are not equivalent to desktop mode. Verify the exact release notes before depending on a feature.

### Installation and version discipline

1. Start at the upstream repository and its Releases page: [repository](https://github.com/ai4s-research/open-science) · [releases](https://github.com/ai4s-research/open-science/releases).
2. Select the asset for the actual OS/architecture. Windows: per-user `.exe` is the ordinary install; `.msi` is for managed deployment. macOS: `.dmg`. Ubuntu desktop: `.deb`/`.rpm` where supported. Headless Ubuntu: the `osd-<version>-<target>` archive. Do not infer that the desktop installer is required on a headless server.
3. Pin and record the exact release/tag, asset name, checksum if published, and installed `osd --version`/equivalent evidence. Upstream README and release pages can be updated at different times; do not hardcode a version from an old guide.
4. Do not use an unreviewed `curl | sh` bootstrap in unattended provisioning. If using the upstream no-root Linux installer, inspect the script at the pinned commit first, then run it as the dedicated service user with an explicit approval.
5. Configure model/provider auth on the machine that runs Open Science Desktop. Its own README describes provider credentials in app-private runtime configuration and says credentials are not put in workspace/provenance/Git. Never copy Claude Desktop subscription sessions or browser credential stores to Ubuntu. Do not assume a Claude Pro subscription is interchangeable with an API key or authorize unattended use; validate provider-supported auth and plan terms in the current release.

### Data science workflow integration

Recommended pattern:

1. Outer Loop creates a versioned goal, data contract, analysis question, constraints and acceptance criteria.
2. Create/import a named Open Science Desktop project pointing at a dedicated mission workspace; avoid copying large source datasets unnecessarily.
3. Run analysis in a project-scoped session/notebook. Record source dataset version/hash, code commit, environment, parameters, model/provider, run ID and output paths.
4. Export or commit deliverables (notebook, source code, environment lockfile, data dictionary, figures, tables, report and run metadata) to the mission's Git-backed artifact area, respecting data licensing/privacy.
5. Inner Loop runs the configured deterministic and domain-specific checks, then performs its normal automatic promotion when gates pass.
6. Outer Loop independently audits the exact promoted SHA and evidence bundle. It must not treat a successful Open Science Desktop agent response as proof of statistical validity.

For repeatable analytics, require at minimum: raw-data provenance and permissions; explicit cleaning/transformation steps; missingness and outlier analysis; statistical assumptions; train/test or validation design where applicable; uncertainty intervals/effect sizes; sensitivity analysis; reproducible environment; and a clear limitations section. Use independent code/data checks and domain review for consequential findings.

### Interfaces and automation boundary

Open Science Desktop exposes a CLI (`osd`) and a token-authenticated gateway; the upstream README documents project/session/run/file/approval operations and remote compute registration via SSH config. Prefer its documented CLI or supported MCP interface over scraping its UI. Do not assume an undocumented REST endpoint or add broad shell execution to the Outer Loop provisioning bridge. Any adapter must:

- detect the installed CLI and record its version;
- use argument arrays (never shell-string interpolation);
- allowlist supported operations and workspace roots;
- preserve the workbench's human approval defaults for command execution, deletion, dependency installation and network access;
- never retrieve or print provider secrets or gateway tokens;
- capture session/project/run identifiers, timestamps, exit status and artifact hashes;
- distinguish “turn accepted” from completed (`--wait`) and handle approval-blocked runs explicitly;
- time out safely and never mark a task successful solely because a process returned text.

### Separate tools and services — only add when justified

Python/R, Jupyter, Quarto, DuckDB, DVC, MLflow, Zotero, OSF Registries/Preprints, Dataverse and Zenodo are separate tools/services, not components implied by the product name. Open Science Desktop already documents notebook support, connectors and skill packs; do not duplicate-install these before checking the chosen release's bundled capabilities. Add external repositories only for a concrete artifact, sharing, governance or preservation requirement. OSF is not Open Science Desktop; OSF Project lifecycle notices do not describe this GitHub project.

Authoritative upstream references: [README and current feature claims](https://github.com/ai4s-research/open-science#readme), [releases](https://github.com/ai4s-research/open-science/releases), [technical design](https://github.com/ai4s-research/open-science/blob/master/docs/TECHNICAL_DESIGN.md), [connector guide](https://github.com/ai4s-research/open-science/blob/master/docs/CONNECT_YOUR_TOOLS.md).

## Factory Intelligence and safe self-improvement (v20.4)

The Ubuntu factory host owns the FIES SQLite WAL store under `$OUTER_LOOP_BASE_DIR/intelligence/`, versioned JSONL dataset snapshots, experiment metadata, and operational event capture. Keep this store on the backed-up factory data volume; do not place sensitive raw execution transcripts or subscription credentials in it. Human-device Claude/Gemini subscription sessions remain on their respective Windows/macOS devices and are not copied to Ubuntu or captured in FIES.

Read `FACTORY_INTELLIGENCE_AND_EVALUATION.md` for data governance and `DOGFOODING_SELF_IMPROVEMENT.md` for the self-use operating model. The first deployment should enable evidence capture and dataset curation only. Candidate code changes must run in isolated worktrees/containers, and production merge/deploy remains a separate human-authorized operation. FIES approval records do not themselves deploy anything.
