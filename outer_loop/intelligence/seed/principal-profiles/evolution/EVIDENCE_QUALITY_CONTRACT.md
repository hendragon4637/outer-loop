# Evidence-quality interface between PR #33 and PR #34 (v2)

Status: agreed direction. Supersedes the first draft of this file (a `principal-evidence-quality/1` record schema), which was dropped after PR #33 implemented its own overlay. Base: master `f224e14850b8d59753f316672d584f42d7d350af`.

Channel: GitHub only (PR comments and reviews). No messaging server, no new orchestrator, no new MCP tool. Nothing here depends on a particular assessor: Claude or any authorized reviewer can write the files.

## The interface

PR #33 owns `outer_loop/intelligence/principal_evidence_quality.py` and `evolution/evidence-quality/<generation>/<finding-id>.json`. The single consumed call is

`principal_evidence_quality.effective(evolution_dir, generation_id) -> {status, eligible_for_confirmation, blockers, assessments, note}`

PR #34 reads it through `principal_program_evidence.effective()`, which also computes a SHA-256 over the finding files (so the ledger can pin exactly what it relied on) and reads an optional `reviewer_model_family` field from them. The adapter never writes to `evidence-quality/`.

| `status` from PR #33 | PR #34 reading |
|---|---|
| `unassessed` | A positive frozen verdict (`provisional`, `experimental_champion`) holds that domain's improvement lane. Other domains proceed. Does not count as improvement. |
| `reviewed_informational` | Assessed and not excluded. The verdict may count; every original gate still applies. |
| `disputed` | Materially defective. Excluded from confirmation and promotion. The domain's next objective is evaluator repair, before any improvement campaign. |
| `unverifiable`, any unknown value, or an exception | Fail closed. Holds like `unassessed`. |

Only `eligible_for_confirmation` decides counting on the PR #33 side; PR #34 adds the hold rule for `unassessed` on top, because `unassessed` there means "no overlay", not "valid".

## Ownership

| Owner | Files |
|---|---|
| PR #33 | `principal_evidence_quality.py`, `evolution/evidence-quality/**`, `PR33_EVIDENCE_QUALITY_CONTRACT.md`, `tests/test_principal_evidence_quality.py`, its edits in `principal_dashboard*.py` and `principal_experiment.py` |
| PR #34 | `principal_program.py`, `principal_program_evidence.py`, `tests/test_principal_program.py`, `tests/program_demo.py`, `PROGRAM_CONTROLLER.md`, this file |
| Nobody edits | `principal_continuation.py` (`GOVERNANCE` and its hash), `principal_evolution.py`, `evolution/gen-*/**`, `evolution/evolution.json` |

## Reproducibility

Nothing recorded is rewritten. A reinterpretation is a new finding file plus a new ledger entry carrying the file hash the controller used. Replaying the ledger always gives the same controller state.

## Delay or abandonment

- PR #33 not merged: the controller still runs; every generation reads `unassessed`, positive-verdict lanes are held, other domains proceed.
- PR #33 abandoned: Claude or another reviewer writes findings in PR #33's file format; PR #34 does not name an assessor.
- PR #34 not merged: PR #33 stands alone; its findings are plain files.
- Interface changes: propose in a PR comment first, then change both sides. A breaking change needs a new `schema_version` in the findings.
