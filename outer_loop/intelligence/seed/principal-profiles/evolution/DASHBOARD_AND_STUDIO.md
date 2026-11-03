# Principal Evolution dashboard and Playbook Studio

Status: experimental, read-only, static. Nothing here changes a production Principal profile, an evaluator policy, a credential or a deployment.

One browser page answers: is the factory improving, what changed, and what evidence supports that. `index.html` is the extended existing dashboard (`principal_dashboard.py`). `studio.html` is the Playbook Studio (`principal_studio.py`). `principal_dashboard_publish.py` builds, validates and publishes both as one static bundle.

## What the dashboard shows

Answer sentence and KPI tiles (each tile states what it counts), the latest recorded result, a 12-row domain matrix with evidence class and next research objective, a chronological timeline (profiles, change, scores with units, evidence dimensions, decision, limitations, artifacts, Git commit, FIES experiment id), a trend-comparability table, and the original tabular views. Evidence classes are kept apart: independent validation, isolated evaluator by the same author (not independent), same-session provisional, inconclusive outcome, and missing data. Unknown is `Unavailable`, never zero.

Reported results come only from `evolution.json` (a FIES export) and the gen-001..004 files in Git. Nothing from the reference mockup is imported. `dashboard/limitations.json` holds limitation lines that are already stated in `RESEARCH_RECORD.md` and `README.md`.

## Data contract

`dashboard/DASHBOARD_DATA_CONTRACT.schema.json` is the reference `reference-v1` schema, vendored byte for byte. Each bundle emits `data/reference-v1.json`, validated against it before anything is published (`validate_schema`, a small built-in subset validator cross-checked against `jsonschema` in the tests). The richer `data/evolution.json` is the input the page renders. Gen-001 is reported as 18/18 vs 18/18 checks (counts recomputed from `gen-001/results.json` and required to equal the FIES scores); gen-002..004 use the FIES mean per-scenario check fraction. They have different metrics, datasets and frozen rubric hashes, so they are separate series and no trend is drawn.

## Refresh

```
python3 -m outer_loop.intelligence.principal_dashboard_publish refresh \
    --data outer_loop/intelligence/seed/principal-profiles/evolution/evolution.json \
    --evolution-dir outer_loop/intelligence/seed/principal-profiles/evolution \
    --publish-dir <dir> --state <campaign state>/resume.json
# or export live from FIES: --base-dir <home> --playbooks <registry> --pack <pack>   (instead of --data)
```

Publish layout: `releases/<bundle hash>/…`, a `current` symlink swapped atomically, `status.json`. Set `PRINCIPAL_DASHBOARD_PUBLISH_DIR` and the dashboard refreshes by itself: after `principal_experiment.record()` (a completed generation) and on a meaningful `Journal.checkpoint` change (state, phase, outcome or blockers). Hooks never raise. If a build, validation or leak scan fails, the last good release stays served with a visible STALE banner and the error (paths stripped) goes to `status.json` and a FIES event `principal_dashboard.refresh`. Same input gives the same release id and no new release.

The bundle is scanned before publish for absolute paths, tokens and private keys. Hidden tests, oracle solutions and worker source are never copied; per-generation artifacts are the allowlisted result, decision, attestation, freeze and arm manifests plus the two profile texts.

## Playbook Studio

- **Source of truth:** the Markdown playbooks in Git. The graph is derived (`parse_playbook`): 7 gates G0..G6 in table order, 7 routing rules, the referenced projects, and one retry edge G5 to G4 where the playbook states a failed quality gate returns to the Inner Loop (this adapter maps Inner Loop to G4, and says so on the edge). The Markdown does not state which rule uses which tool, so that is not drawn.
- **Traceability:** every node keeps its file, line range and line hash. `parity()` recounts the Markdown independently; `validate_graph()` checks unique ids, edge endpoints, single entry, reachability and undeclared cycles. All 12 pass.
- **Rendering:** static inline SVG plus the Mermaid source of the same graph and full text tables. No script, no network, strict CSP, all text escaped.
- **Versions and compare:** production v0.3 for all 12 domains (hash checked against `MANIFEST.json`); for Software Engineering the three experimental candidates (`b6d4e6a85eee` gen-001..003, `38343cf8ad0c` gen-004, `0cd8d6665af4` gen-005) against v0.3, with node and line diffs and the FIES outcome of each generation, shown per generation and not pooled.
- **Editing: not delivered.** The page is static and has no authenticated write API. The registry's only edit surface is one appended addendum; `split_candidate`/`join_candidate` prove that surface round-trips losslessly for every registered candidate. Candidates are still authored through `Playbooks.register` in Git, so a human and Claude edit the same text. A visual editor would need an authenticated draft/PR path first.
- **Dependencies:** states `discovered, assessed, planned, installed_unverified, verified, unavailable, rejected, deprecated`. Everything named in a playbook starts as `discovered`, kind `unclassified`. `verified` needs a recorded passing smoke test with time and evidence and the registry loader rejects it otherwise. Optional records go in `studio/dependencies.json` in this directory.
- **Claude access:** `studio/graphs/<domain>.json` in the bundle is the same structured definition (with its sha256), derived deterministically from the Git text.

## Limits

- The LAN publish path is not set up. See the PR for what was and was not verified, and from where.
- The FIES id is shown as text; there is no FIES web page to link.
- Gen-001 has no structured hypothesis or decision in FIES (it predates them); those cells say Unavailable, plus one line in `dashboard/limitations.json`.
- Evidence dimensions are derived from files in Git (attestation, results, freeze); gen-001 has no attestation, so its review is `same_session_provisional` by absence of verifiable independence, as the research record states.
- One principal and one model family run everything; attestation is unsigned. These apply to every number on the page.
