# Principal evolution (experimental, isolated)

Additive layer for the self-improvement starter. Code: `outer_loop/intelligence/principal_evolution.py` (scenario import, resume journal, playbook registry, paired gate, export) and `principal_dashboard.py` (static HTML). System of record: FIES events and `experiments` rows named `principal-evolution/<generation>`. Git holds the artifacts.

Nothing here edits a production Principal profile, an evaluator policy or a protected control. A champion in this registry is a research label, not a deployment.

## gen-001 (software_engineering)

| Item | Value |
|---|---|
| Baseline | production v0.3 SE playbook, byte copy (`gen-001/profiles/baseline.md`) |
| Candidate | baseline plus one appended addendum (`profiles/addendum.md`), written from the S-01 run only |
| Matched scenarios | S-software_engineering-02 and -08, both `validation` partition |
| Frozen before any arm | contracts, hidden tests, mutation tool, criteria (`gen-001/frozen/`, commit order in git) |
| Order | S-02 baseline first, S-08 candidate first |
| Worker | Claude Code cloud session (not Claude Desktop). It also wrote the tests, the addendum and the grader. |
| Result | all 18 outcome checks passed in both arms: a tie, so the gate says `inconclusive`. No improvement is claimed. |

What the tie means: the tasks and the threshold checks were too easy to separate the arms (ceiling effect). The candidate arm killed 14 of 14 mutants in each scenario and the baseline arm 14 of 14 and 18 of 19. That raw difference was not a frozen criterion, so it is descriptive only.

Evidence labels: `objective_verified` for the measured outcomes (deterministic frozen checks were executed), never `independent_reviewed`. The arm worker could read the hidden tests (`worker_saw_hidden_tests`), the arms are single draws by one model, and the 180 scenarios are public.

## Reproduce

```
python3 outer_loop/intelligence/seed/principal-profiles/evolution/gen-001/run_experiment.py grade      # rewrites results.json (about 45 s)
python3 -m unittest tests.test_principal_evolution tests.test_principal_evolution_gen001
python3 -m outer_loop.intelligence.principal_evolution --base-dir <home> --playbooks <registry> --pack <progressive-180-v1> --out evolution.json
python3 -m outer_loop.intelligence.principal_dashboard evolution.json dashboard.html
```

## Resume

`resume.json` lives in the campaign state directory (AI device: `outer-loop-home/principal-evolution/state/principal-evolution-campaign/`). Interrupted side-effecting jobs become `needs_reconciliation` and are never re-run automatically.

## Autonomous continuation (PR #30)

gen-002 to gen-004 were run under the continuation rules (`principal_continuation.py`, `principal_experiment.py`): provisional, ceiling tie, then a new candidate rejected for one regression. Findings, corrections, limits and reproduce commands: [`RESEARCH_RECORD.md`](RESEARCH_RECORD.md). Record integrity is pinned by `tests/test_principal_gen_records.py`. No champion exists.

## Dashboard and Playbook Studio

`index.html` (the extended dashboard) and `studio.html` (read-only decision graphs of all 12 playbooks, version comparison, dependency lifecycle) are built and published by `principal_dashboard_publish.py`, refreshed after each completed generation and meaningful checkpoint. Design, data contract, refresh, limits: [`DASHBOARD_AND_STUDIO.md`](DASHBOARD_AND_STUDIO.md). Tests: `tests/test_principal_dashboard_acceptance.py`, `tests/test_principal_studio.py`.

## gen-005 (software_engineering)

Narrowed candidate (v0.3 + one addendum on ambiguity bounding only) vs v0.3, 3 fresh scenarios (D01, D07, D08), hidden tests graded on the AI device. Result: `provisional`, delta +0.0333, no regressions, decision `stop_budget`. The delta comes from one defective hidden test (a clock rewind the contract does not allow); every other check is at a ceiling. No champion. See `RESEARCH_RECORD.md`.

## Program controller (PR #34)

`PROGRAM_CONTROLLER.md` describes the controller that plans bounded successor campaigns above this loop. `EVIDENCE_QUALITY_CONTRACT.md` is the interface for evidence-quality assessments. Neither changes any generation record.

## Next generation (not started)

The 4-generation budget for this run is spent. A new run would need new scenarios, a hidden-test review step before freeze (reject tests that assume anything the contract does not state), and an evaluator that does not share the principal or model family. Without that, the best reachable verdict stays `provisional`.
