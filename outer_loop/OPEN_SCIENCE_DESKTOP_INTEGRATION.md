# Open Science Desktop integration guide

## Exact product

This guide is specifically about [ai4s-research/open-science](https://github.com/ai4s-research/open-science), branded **Open Science Desktop** (formerly Open Science). It is the user's chosen AI workbench for data science and analysis. It is not OSF / Open Science Framework.

## What it contributes

- Research-oriented agent workflow skills: exploration, literature survey, experiment suite, paper writing and integrity auditing.
- Notebook authoring/execution, Python and R support, figures, tables, reports and viewers.
- Reproducible run records and workspace provenance (feature availability differs between desktop and headless modes).
- MCP connectors and extensible skills; remote compute via SSH/Slurm/Modal/notebook-batch workflows as documented upstream.
- A model-agnostic UI backed by a bundled isolated OpenCode sidecar.

Treat these as claims from the upstream README for a particular revision. Check `PROGRESS.md`, release notes and actual installed build before relying on a feature; upstream explicitly labels the product beta and warns that research outputs require verification.

## Install choices

### Human workstation (recommended for interactive analysis)

Install from the official Releases page for Windows or macOS. Use the Windows per-user installer (`.exe`) unless managed deployment requires `.msi`; use the signed/notarized `.dmg` on macOS. Launch once, inspect Settings and record app/CLI version. The desktop installer also supplies the `osd` CLI after first launch.

### Ubuntu AI host (optional headless workbench)

Use the official headless archive for the matching Linux architecture when you want an independent persistent research workbench. Extract it into a versioned directory owned by a dedicated unprivileged account. Test interactively before writing a systemd unit. Bind the gateway to loopback or a trusted private interface; use a strong generated gateway token and firewall/VPN restrictions. Do not expose it publicly. Do not enable `osd approval set full` for an unattended host as a convenience default: upstream describes it as explicitly disabling prompts for commands, deletions, installs and network access.

The documented `osd server --lan` is an opt-in LAN gateway. Prefer loopback plus SSH tunnel where practical; if LAN mode is required, firewall to known private subnets and protect the token. Never put gateway tokens in Git, shell history, ordinary logs or Outer Loop artifacts.

## Model authentication and subscriptions

Open Science Desktop uses its own OpenCode sidecar/provider configuration. Configure only a provider auth method supported by the exact installed version. A Claude Desktop subscription login/session is not automatically an API key and must not be copied to Ubuntu, OpenCode or Open Science Desktop. If using a subscription-backed ACP agent, verify upstream support and provider terms; do not assume that a subscription permits unattended service automation. The workbench README documents provider credentials as app-private and says they are not written to workspace/provenance/Git. Preserve that separation.

## Suggested factory workflow

1. Outer Loop prepares a versioned analysis brief: question, population/units, data sources and licenses, exclusions, outcomes, methods, acceptance criteria and unresolved assumptions.
2. Researcher creates a dedicated Open Science Desktop project and session for that mission.
3. The workbench performs literature exploration, analysis/notebook work and report generation. Use project-scoped workspaces; configure per-project MCP before the first session touches the folder because upstream documents configuration caching.
4. Export artifacts into the mission's designated repository: source notebook/scripts, lockfile/environment, data dictionary, transformation log, results, figures, report, and run identifiers. Avoid committing restricted/raw data unless policy permits it.
5. Inner Loop independently validates the outputs and keeps its existing automatic promotion semantics.
6. Outer Loop audits the exact promoted commit and evidence package, not merely the Open Science Desktop conversation.

## CLI examples (from upstream README)

```bash
osd project new "Analysis - <mission-id>"
id=$(osd session new --project "Analysis - <mission-id>")
osd session send "$id" "Analyze the approved dataset; create a reproducible notebook and report" --wait
osd fs ls figures/
osd fs get report.md --output ./report.md
```

`--wait` is important: accepted/queued is not completed. Handle permission/approval waits explicitly. `osd session send --json` can be used for machine-readable responses where supported by the installed CLI; validate the exact version's `osd --help` before integrating. Do not infer CLI flags from a different release.

## Factory integration contract

The optional `outer_loop.openscience_desktop.OpenScienceDesktopClient` wraps a small documented CLI subset with argument arrays and no shell interpolation. It is an adapter, not a scheduler, not a credential manager and not a replacement for the full upstream API. It requires `osd` already installed and on PATH (or an explicit executable path). It does not provision Open Science Desktop or bypass its approvals.

Capture for each run: product version, project/session ID, prompt/goal version, start/end timestamps, exit status, output paths, artifact SHA-256, environment/lockfile, source-data hash and reviewer outcome. Redact tokens and credentials. A successful CLI exit is only execution evidence, not proof of scientific correctness.

## Data analysis quality checklist

- Dataset origin, version, license, access restrictions and hash recorded.
- Units, schema, data dictionary and cohort/filter criteria explicit.
- Missingness, duplicates, outliers and transformations documented.
- Statistical method assumptions checked; effect sizes and uncertainty reported.
- Validation split / cross-validation / leakage controls appropriate to the task.
- Sensitivity/robustness checks and limitations included.
- Notebook can be re-run from a clean environment or deviations are explained.
- Figures reconcile with source tables and code; citations/DOIs resolve.
- Independent statistical and domain review performed for consequential claims.

## Official references

- Repository and README: https://github.com/ai4s-research/open-science
- Releases: https://github.com/ai4s-research/open-science/releases
- Technical design: https://github.com/ai4s-research/open-science/blob/master/docs/TECHNICAL_DESIGN.md
- Connectors: https://github.com/ai4s-research/open-science/blob/master/docs/CONNECT_YOUR_TOOLS.md
- OSF is a different product: https://osf.io/
