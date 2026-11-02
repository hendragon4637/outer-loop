# Validation report

| Check | Result | Notes |
|---|---|---|
| Python compileall | PASS | All Python files compile. |
| Goal model smoke tests | PASS | Critical uncertainty blocks; resolved uncertainty passes; missing acceptance criteria blocks; goal factory creates v1. |
| Bash syntax | PASS | Both remote-admin scripts pass `bash -n`. |
| Sudoers syntax | PASS | `visudo -cf ops/remote_admin/outer-loop-admin.sudoers`. |
| JSON registries | PASS | Both registry JSON files parse. |
| Admin action deny test | PASS | Unknown action exits 64. |
| Full pytest | BLOCKED | Collection fails because LangGraph is not installed in the build environment. No claim of full test-suite success. |
| Live Ubuntu/SSH/Claude Desktop | NOT RUN | Requires the user's LAN devices and Ubuntu host. |
| Live provider/GitHub/Gitea integrations | NOT RUN | Credentials and external hosts are not available in this environment. |

The bootstrap script repeats sudoers validation on the target Ubuntu device. Review the generated setup and run it in a staged pilot before enabling unattended execution.

## v20.3 Open Science Desktop follow-up

- Python compileall: PASS after adding the optional `openscience_desktop.py` CLI adapter.
- Domain catalogue JSON parse: PASS.
- Archive integrity: PASS.
- Focused pytest collection for the adapter and goal-model tests: BLOCKED at package import because `langgraph` is absent in this build environment; no test pass is claimed.
- The correct product is `ai4s-research/open-science` (Open Science Desktop), not OSF. See `outer_loop/OPEN_SCIENCE_DESKTOP_INTEGRATION.md`.
- Adapter is not yet wired into the Outer Loop scheduler/task graph; it is an optional callable integration primitive only.

## v20.4 validation addendum

- Python syntax compilation: run as part of release validation.
- FIES unit tests cover event persistence/hash, dataset provenance and immutability, append-only assessments, descriptive agreement, approval gate enforcement, and candidate-case status.
- Full package pytest collection may require the project's declared LangGraph dependencies; see the delivered validation report for exact execution outcome.
- FIES does not yet instrument every graph node/tool/audit/promotion event and does not run self-improvement or deployment autonomously.
