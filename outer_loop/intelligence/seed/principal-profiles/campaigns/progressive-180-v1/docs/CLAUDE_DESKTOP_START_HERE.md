# Claude Desktop — start here

This ZIP is a **scenario and campaign operating pack**, not a Claude Desktop plugin or an MCP server. It contains 180 authored synthetic cases, a lightweight ledger, and instructions the Claude Desktop Principal can use immediately. It does not bypass interactive session requirements.

## Setup on Windows (human device)

1. Extract the ZIP to a normal working folder (for example `C:\factory-campaign`). Use the Python installed on the device **or** run the companion CLI on Ubuntu through your existing secure access method. No new MCP is required.
2. Make `docs/PRINCIPAL_CAMPAIGN_INSTRUCTIONS.md`, `config/stages.json`, and the chosen scenario JSON available to a Claude Desktop chat (attach them or provide file content using a **currently connected supported** file integration).
3. Keep the approved Claude Desktop domain Principal v0.3 profile active. Do not assume BMAD, ECC, Claude Code skills or Cowork commands are available in Claude Desktop chat unless they are actually installed through a supported environment.
4. Run `python scripts/campaign.py validate` then `python scripts/campaign.py next --stage 1`. Use `begin <id>` to create a run directory; give Claude Desktop the selected scenario JSON and its run ID.
5. Ask Claude to follow the instructions in the Principal Campaign Instructions file. Save real output artifacts and a completed RUN_TEMPLATE.md in the run folder. Use `record RUN_ID completed` only after independent checks and evidence have been written; otherwise mark blocked/failed/needs_review.
6. Move to the next stage only upon evidence-backed review of its gates. `next` does **not** auto-unlock stages; progression is a human-authorized process.

## Ubuntu execution

The supplied Python runner uses only the standard library and works on Ubuntu. Put state and artifacts on persistent disk; back up the SQLite database and corresponding runs directory. `--state /srv/factory/campaign/campaign.sqlite3` changes the storage location.

For unattended model-backed campaigns, an **existing authorized** command-executable worker must be connected with sandboxed credentials, observable outputs and independent grading. The ZIP does not include such a connector, claim that Claude Desktop is callable headlessly, or turn scenario JSON into executable code.

## Key commands

```bash
python scripts/campaign.py validate
python scripts/campaign.py list --stage 1
python scripts/campaign.py next --stage 1
python scripts/campaign.py show S-software_engineering-01
python scripts/campaign.py begin S-software_engineering-01
python scripts/campaign.py record RUN_ID needs_review --notes "Tests pending"
python scripts/campaign.py status
python scripts/campaign.py history
```

**v21.1 integration:** the existing v21.1 CLI only accepts its own built-in scenario generator, not these JSON case files. See `docs/V21_1_INTEGRATION.md`. Do not call this pack a drop-in v21.1 import.
