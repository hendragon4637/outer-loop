# Outer Loop v20.2 — goal convergence + Claude Desktop LAN provisioning

This package is based on the supplied `outer-loop-v20-integrated-update.zip` (which includes the previously delivered concurrency, artifact and Gate 0–4 patches), with additional goal-convergence foundations, heterogeneous domain/Principal catalogues, and a restricted Claude Desktop → Ubuntu LAN SSH provisioning channel.

## Start here

1. `outer_loop/CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md` — configure Claude Desktop on Windows/macOS to provision the Ubuntu AI host over LAN SSH.
2. `outer_loop/DEPLOYMENT_STACK_GUIDE.md` — device placement, installation order, runtime constraints, Open Science stack and current limitations.
3. `outer_loop/GOAL_CONVERGENCE_DESIGN.md` — specification convergence and domain architecture.
4. `outer_loop/OPEN_SCIENCE_DESKTOP_INTEGRATION.md` — integration guide for the exact ai4s-research/open-science workbench used for data science and analysis.
4. `UPDATE_NOTES.md` — exact changes and validation status.

## Important

- The provisioning MCP exposes fixed actions, not a general shell.
- One initial trusted administrator SSH session is required to bootstrap the restricted account. Claude cannot establish trust to an unreachable host by itself.
- The Inner Loop still automatically promotes after its configured verification passes. Outer Loop independently audits the exact promoted artifact/SHA.
- The new goal model is a foundation; the persistent discovery graph and production registries are not yet complete.
- Full pytest collection requires the project's declared dependencies (notably LangGraph). It did not pass in this build environment because `langgraph` was not installed.

## v20.4 — Factory Intelligence and Dogfooding

This update adds the initial FIES implementation and safe self-improvement operating model. Read `outer_loop/FACTORY_INTELLIGENCE_AND_EVALUATION.md` and `outer_loop/DOGFOODING_SELF_IMPROVEMENT.md`. New CLI group: `outer-loop fies`.

The implementation captures selected project/run/submission/observation events; supports unreviewed candidate-case export, immutable JSONL dataset publication, append-only expert assessments, descriptive agreement reports, experiment records, and human approval gates. It deliberately does not self-merge or deploy code.
