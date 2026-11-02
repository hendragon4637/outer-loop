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

## Next generation (not started)

Freeze new criteria first: harder matched tasks or graded metrics that can separate the arms, at least 3 pairs, an evaluator and test author that are not the arm worker. Without an independent evaluator the best reachable verdict stays `provisional`.
