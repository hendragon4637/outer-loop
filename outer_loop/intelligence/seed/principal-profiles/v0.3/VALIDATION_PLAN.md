# Acceptance and installation validation

## Per-profile install review
- [ ] Reference URL is publisher/maintainer source, upstream repository is current, license reviewed.
- [ ] Method and installation match real client surface (Claude Desktop chat / Cowork / Claude Code / OpenCode).
- [ ] Any MCP server runs with a documented transport; tested for LAN/cloud reachability without exposing private hosts.
- [ ] Ubuntu process runs under separate least-privilege identity with bounded paths, budgets and logs.
- [ ] Read-only check passes; missing tools trigger fallback instead of invented results.
- [ ] Write, publication, cost and privileged operations require explicit approval.
- [ ] Artifacts have versioning, traceable inputs, source claims and rollback where relevant.
- [ ] Independent Outer Loop evaluates promoted artifact; FIES records all results.

## Initial integrated pilots
1. Software: feature with clear spec, tests, PR, independent review using one of Matt Pocock Skills/BMAD.
2. UX: short design brief → interactive prototype → Playwright screenshot/a11y audit and human preference check.
3. Data science: public licensed dataset → reproducible notebook → holdout/MLflow run; no leakage.
4. Research: 10–20 primary references → claim/citation map → reproduced analysis with qualified critique.

## Pass/fail
The profile is *operational* only after the native runtime and actual MCP/skills are smoke-tested, a full task reaches artifact review and an auditor verifies provenance and acceptance. A Markdown document or successful ZIP extraction is not an operational test.
