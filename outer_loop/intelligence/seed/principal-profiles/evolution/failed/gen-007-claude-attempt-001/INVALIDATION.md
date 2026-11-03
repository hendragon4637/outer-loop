# Generation 7, Claude attempt 001: voided before recording

Status: sealed, evaluated, **not recorded**. No FIES experiment, no registry entry for the candidate, no controller ledger entry. Budget used for camp-003: 0 of 2 (ledger seq 32, head 5b50c5a7).

Everything in this directory is exactly as it was when the attempt stopped, moved here by `git mv`. The freeze commit (a2acfb6), the module commit (2117011) and the arm seal commit (5d8df45) stay in the branch history.

## Why it was voided

1. **The frozen candidate cannot be registered.** Recording calls `Playbooks.register`, whose addendum lint (`WEAKEN` in `principal_evolution.py`) rejects any appended text matching "waive ... human". The candidate ended with "This addendum does not waive human review or authorize production writes." The lint is a regex and does not read the negation, so registration failed with `addendum lint: tells the worker to waive a control`. The lint is a protected evaluation control; it was not edited and not bypassed. The candidate text is part of the freeze (profile hash a8c890d2...), so it could not be edited in place either. The failure came from not running the registration step before the freeze. Nothing was written to FIES or the registry before the failure (the UX baseline entry in the registry predates this attempt).
2. **The frozen evaluator mis-counted rows when `results-table` sits on the `<tbody>`.** The scenario text says `results-table` is "the rows currently shown (one `<tr>` per matching row)". Both S05 arms put the hook on the `<tbody>`. The evaluator looked only for a `tbody` inside the hook, found no rows, and failed `S05_defaults_and_summary` and `S05_filter_applies` for both arms (13/15 each). The reference pages and the 17 mutants had the hook on the `<table>`, so validation never covered this placement. By the frozen repair policy an evaluator bug voids the run.
3. **The frozen text misdescribed the verdict machinery.** `classification` says `compare()` "can return at most inconclusive" for protocol-only evidence. It returns `rejected` with reason `protocol_only` (existing test `test_principal_evolution` pins this). Recording it as `rejected` would set the candidate's lineage state to rejected on evidence that cannot judge merit.

## What the as-run evaluation showed (descriptive, not scored, not a result)

Frozen evaluator d412d75a... run unmodified on the AI device (Playwright 1.64.1, Chromium 156). Checks passed:

| scenario | baseline | candidate |
|---|---|---|
| S03 medication reminder | 14/14 | 14/14 |
| S05 analytics filter | 13/15 | 13/15 |
| S07 government form | 14/14 | 14/14 |

An unscored diagnostic copy of the evaluator that also accepts the hook on the `<tbody>` gave 15/15 for both S05 arms. In every pair the arms tied, so the defect did not change any difference between arms. Raw files stay on the AI device under `outer-loop-home/principal-evolution/private-evaluators/gen-007-claude/run/` (mode 0700/0600):

- `out/objective-results.json` sha256 6c25f58ea81583ce517af0d7ad057e020ba02343a913bed400ddde3fad1fbf27
- `diagnostic-unscored/objective-results.json` sha256 a737c9eebd1c6ba855c5af69a3c3edbdd20905137020856d3833842f4385032b
- `DIAGNOSTIC-UNSCORED-ux-eval-tbody.cjs` sha256 84c4765cfee4dc5044a5dbe74e5f974a856438c6c7420082d95538647f98ab51

## Author provenance (audited from the subagent transcripts)

Each of the six authors read only its own `BRIEF.md` and wrote only inside its own output directory. Baseline and candidate briefs of a scenario differ only in the playbook text (the candidate addendum) and the workspace label. Three authors (w2, w3, w4) never rendered their page in a browser; the others did.

## Why the redo is not outcome-driven

The attempt ended in a tie on every pair, so no result motivates a rerun. The causes above are procedural and would have applied whatever the scores were. The redo uses a lint-clean candidate (the same addendum without its last sentence), an evaluator that accepts the hook on a `<table>` or a `<tbody>`, a corrected classification, a pre-freeze registration check, and six new arms authored after the new freeze.
