# Update notes — v20 convergence and Claude LAN provisioning update

This update starts from `outer-loop-v20-integrated-update.zip`, which already incorporated the supplied concurrency, artifact, and Gate 0–4 patch bundles. It does not silently replace the user's v20 architecture or change Inner Loop promotion semantics.

## Added

1. `outer_loop/goals/models.py`: versioned goal/specification primitives for North Star, requirements, quality dimensions, assumptions, uncertainties, decisions, evidence and preference examples; deterministic convergence readiness report.
2. `outer_loop/registries/domain_catalog.json`: all initial domain families, with maturity labels that distinguish catalogue coverage from operational readiness.
3. `outer_loop/registries/principal_registry.example.json`: seed Principal roles and escalation boundaries.
4. `outer_loop/GOAL_CONVERGENCE_DESIGN.md`: the two-mode discovery design and current implementation boundary.
5. `outer_loop/CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md`: Windows/macOS Claude Desktop to Ubuntu LAN SSH provisioning guide.
6. `outer_loop/remote_admin_mcp.py`: restricted stdio MCP provisioning bridge with six fixed actions; no arbitrary shell/path/package parameters.
7. `ops/remote_admin/`: one-time bootstrap, root-owned fixed-action router and exact sudoers policy.
8. Updated deployment/MCP/README guides, including the correctly identified Open Science Desktop integration.
9. `outer_loop/tests/test_goal_convergence_models.py`: focused readiness tests.

## Security model for Claude Desktop provisioning

Claude Desktop launches local MCP over stdio on the human device. SSH transports stdio to a dedicated Ubuntu account with a forced command. The key is restricted with OpenSSH `restrict`; the account can invoke only four exact sudo commands through a root-owned router. It does not receive a general shell, Docker access, arbitrary package installation or credential export. Provisioning identity is separate from the normal Outer Loop lifecycle service identity.

## Validation performed in this update

- Python `compileall` passed for all Outer Loop Python files before packaging.
- `bash -n` passed for the remote-admin bootstrap and action-router scripts.
- Domain catalogue parsed; `visudo -cf ops/remote_admin/outer-loop-admin.sudoers` passed in the build environment and is repeated during Ubuntu bootstrap.
- Focused pytest collection is blocked in this build environment because `langgraph` is not installed. The test suite is therefore **not reported as passing**.
- No live LAN SSH, Claude Desktop, Ubuntu package installation, systemd deployment, or Git provider integration test was possible in this environment.

## Not yet implemented / known boundaries

- Goal models/readiness are added, but not yet connected to a persistent LangGraph interactive + autonomous discovery graph or a production database-backed Goal Registry.
- Principal/domain catalogues are seed registries, not a complete runtime policy engine or mature domain packs.
- The provisioning MCP only installs baseline packages, optional R/scientific-computing OS dependencies, an isolated Outer Loop runtime from the staged source snapshot, and an optional Python data-science profile. It does not configure Git remotes, install every specialist application, create secrets, or enable services.
- The existing Git mirror still has the previously documented dual-push/token-in-URL limitation; GitHub-canonical/Gitea-mirror enforcement is not claimed.
- No durable Windows/WSL or Mac worker daemon or Temporal orchestration layer is added.
- The exact Ubuntu bootstrap must be run once from an existing trusted administrator session; Claude cannot safely bootstrap SSH access to a host it cannot yet reach.


## Open Science Desktop correction (follow-up)

The earlier guide incorrectly interpreted the user's phrase “OpenScience” as Open Science Framework (OSF). The intended product is https://github.com/ai4s-research/open-science, branded Open Science Desktop (formerly Open Science), which the user used for data science and analysis. Removed the OSF Projects lifecycle discussion from the product integration section and replaced it with an explicit identity distinction. Added `OPEN_SCIENCE_DESKTOP_INTEGRATION.md`, an optional CLI adapter (`openscience_desktop.py`) and focused tests; added integration metadata to the data-science and scientific-research domain catalogue. OSF/Dataverse/Zenodo/Zotero are now explicitly separate optional services, not synonyms or assumed dependencies.

Upstream feature descriptions are version-sensitive. The guide instructs operators to pin the actual release, verify CLI help, and validate headless limitations rather than assume all desktop capabilities exist on Ubuntu.

## v20.4 — FIES and controlled dogfooding

- Added `outer_loop/intelligence/store.py`: SQLite WAL evidence store, event provenance hashes, immutable versioned JSONL datasets, candidate-case drafting, append-only expert assessments, descriptive agreement reports, experiment records, and hard approval checks.
- Added `outer-loop fies` CLI commands for status, event capture/listing, candidate export, dataset publication/listing, assessments, agreement, experiment recording, and human approval.
- Added best-effort event capture at project initialization, run start/submission, evaluation-plan submission, and user observation logging. Telemetry failure never blocks core work.
- Added FIES architecture and lifecycle guide plus a dogfooding/self-improvement safety and operations guide.
- Added focused FIES store tests.
- Self-improvement is candidate-only: isolated worktree, tests/evals, independent audit, explicit human release authorization, separate deployment. No autonomous production self-modification.


## v20.5 — controlled factory dogfooding

Adds isolated self-improvement Git worktrees, a fixed shell-free check runner, protected-path proposal blocking, hash-bound local review bundles, and human-only release guidance. See `outer_loop/intelligence/SELF_IMPROVEMENT_OPERATIONS.md` and `VALIDATION_REPORT_v20.5.md`.
