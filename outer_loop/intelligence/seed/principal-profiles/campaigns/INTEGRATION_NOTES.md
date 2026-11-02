# Progressive 180-scenario campaign — repo integration notes (2026-11-02)

`progressive-180-v1/` is the owner-supplied pack, kept verbatim except one hardening: `scripts/campaign.py begin --run-id` now rejects ids that are not `[A-Za-z0-9][A-Za-z0-9_.-]{0,99}` (the id became a directory name). Everything else, including the pack's own README and tests, is unchanged. Its 180 scenario files verify against its `MANIFEST.json`.

## What the pack is and is not
Data (120 single-domain, 36 cross-domain, 24 self-improvement scenarios) plus a manual run ledger. It is **not** read by the v21.1 research lab (`research_lab_cli.py` has no external-scenario import; adding one is a separate, reviewed change). It runs nothing by itself. The scenario text is synthetic and `not_gold`; its `objective_checks` are public rubric lines, so the files are not a secret held-out benchmark.

## Added around it
- `register_pack.py`: `python3 register_pack.py` verifies the pack; `--publish --base-dir <FIES home>` registers dataset `factory-principal-scenarios-180@1` (180 records, `executed: 0`). It also **proposes a frozen partition per scenario** (`sha256("id:seed")` cut at the pack's 0.6/0.2/0.15/0.05 fractions). The pack does not define the hash, so this rule is an integration-time proposal; the owner may replace it before any real experiment starts. Labels only, nothing is hidden.
- `stage1-runs/`: first Stage 1 run (S-software_engineering-01) with a **non-OpenCode worker** (Claude proxy session). Ledger status `needs_review`. The sqlite ledger is git-ignored; `ledger-history.txt` and `ledger-events.json` are the committed export.
- `tests/test_principal_180_pack.py` (repo level): pack integrity, tamper detection, partition stability, run-id hardening, Stage 1 run integrity.

## Running the next scenario with a worker other than OpenCode
1. `python3 progressive-180-v1/scripts/campaign.py --state <dir>/campaign.sqlite3 next --stage 1` then `begin <id> --run-id <safe-id>`.
2. Hand `runs/<id>/scenario.json` and `progressive-180-v1/docs/PRINCIPAL_CAMPAIGN_INSTRUCTIONS.md` to any worker: a Claude Desktop session (manual chat, answers written into the run folder), a Claude proxy session like this one, or an admin command behind `ops/worker-adapters/mailbox_worker.py` for the v21.1 lab. Nothing automates Claude Desktop.
3. Record with `record <run-id> needs_review|completed|failed|blocked`. Use `completed` only after independent checks.
4. Stages do not unlock themselves. Stage 1's gate (config/stages.json) is **not met** by the S-01 run; see its `decision-and-handoff-log.md`.
