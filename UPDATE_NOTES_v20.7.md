# v20.7 Update Notes — Harness Optimization Engine

Adds a factory-owned, Harness²-inspired harness optimization experiment ledger. It supports candidate proposal, externally executed probe recording, composition, held-out evaluation recording, independent-review request, and human-authorized reusable experience publication. It emits append-only `harness.*` events into FIES.

This is intentionally not a full Harness² executor or automatic optimizer. It does not call model APIs, execute probes, generate candidates, alter active harnesses, or deploy changes. The pilot is software-engineering-first and explicitly treats seed v0.1 cases as unreviewed candidates rather than gold evaluation data.

## Merge notes (applied onto master after PRs #3-#9)

The v20.7 upload was built on commit `a6f4344` (PR #2). It was imported verbatim on that base
(`import/v20.7-zip`) and merged three-way into master. Deviations from the upload:

- `outer_loop/cli.py`: one conflict (both sides appended command groups at the end); both kept.
- `pyproject.toml`: package name stays `outer-loop` (upload renamed it `outer-loop-factory`, which would orphan existing editable installs); version `0.20.7`; the `tracing`, `mcp`, `openai`, `google` extras are kept.
- `outer_loop/requirements.txt`: `pydantic` and `python-dotenv` added (the upload dropped them; the code imports both).
- `.gitignore`: union of master's and the upload's rules. The upload's version dropped `.env`, `*.zip`, `.venv`, `.sisyphus`.
- `outer_loop/openscience_desktop.py`: `shell=False` passed explicitly (the upload's own test requires it); test compares argv as a list.
- `ops/remote_admin/bootstrap_admin_access.sh`: the staging `rsync` now excludes `.env`, `outer-loop-home`, `.venv` and sqlite files, because the staged tree is world-readable. Text says six sudo subcommands, not four.
- `outer_loop/mcp_server.py`: 25 MCP tools, one per `outer-loop fies` command (the upload added the CLI group without them, which fails scenario 31). `fies_approve`, `fies_dataset_publish` and `harness_experience_publish` need `human_confirmed` + `approved_by` and are logged. `self_improvement_create` takes a `project_id` and works on that project's workspace only, not an arbitrary path. Files become inline JSON.
- `tests/test_mcp_fies_tools.py`: gating test for the above.

The upload's own validation reports say its tests were never run with LangGraph installed and nothing was tested live on Ubuntu. Results for this merge are in the pull request description.
