# AQ-005 experiment harness (INTERNAL, dev tooling, not deployed)

Mode B experiment: Builder-generated pages scored by deterministic gates. Evidence class INTERNAL, NON-ISOLATED, NON-BLIND.

- `tasks.json` six frozen task specs (T1-T3 development with checklist, T4-T6 held-out brief without checklist), gate definitions G1-G10.
- `templates.py` A0 baseline and N negative-control fixtures (Principal-authored).
- `probe_extra.js` focus visibility, control labels, content counts (offline Chromium). Used with `tools/artifact_probe/probe.js` (axe, layout).
- `score.py` combines probe.json + extra.json into per-artifact gate results. Tests: `tests/test_aq005_score.py`.
- `qg_run.py` + `run_qg.sh` shadow quality-graph runs in an isolated FIES under bwrap (no network). Pair input is a deterministic gate proxy, not an evaluator.

Reproduce: `node probe.js --manifest m.json --out OUT --shots && node probe_extra.js --manifest m.json --out OUT`, then `python3 score.py --probe OUT/probe.json --extra OUT/extra.json --tasks tasks.json --map map.json --out OUT/scores.json`.
Results and limits: see the Project docs `AQ-005_preregistration_mode_B.md`, `AQ-005_preregistration_amendment_1.md`, `AQ-005_mode_B_consolidated_report.md`.
