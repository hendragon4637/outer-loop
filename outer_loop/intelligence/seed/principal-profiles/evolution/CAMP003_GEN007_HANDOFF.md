# Campaign 003, Generation 7: state and handoff for the next session

Written by the Claude Desktop Principal on 2026-11-03. Everything below is what the repository and the AI device showed at that time. Nothing here is a promotion, a champion, or independent validation.

## State

- Campaign camp-003 has used 1 of its 2 generations. Generation 7 is recorded. Generation 8 has not been started and must not be started without a separate owner decision.
- Controller ledger (`outer-loop-home/principal-evolution/program/ledger.jsonl`): 33 entries, hash chain intact, last entry `generation_recorded` for gen-007, action `escalate_difficulty` (recommended, not executed).
- FIES experiment `0af718d5-39db-41f3-88f2-1778a6ed99fa`, name `principal-evolution/gen-007`, status `evaluated`, verdict `inconclusive`.
- Gen 5 is still `disputed`. Gen 6 is still `inconclusive`. gen-001 to gen-006 and the governance, lint and compare code are byte-identical to master `1c549b0`.

## What Generation 7 was

Domain `ux_product_design`, three matched scenarios (S03 medication reminder, S05 analytics filter, S07 government form), one baseline and one candidate project each (six fresh functional pages). Protocol `principal-ux-protocol/2`, frozen before any arm existed. Browser checks at 390x844, 768x1024 and 1440x900 with Playwright 1.64.1, Chromium 156, axe-core 4.14.0.

Result: all six arms passed every frozen check (14, 15 and 14). Every pair ties at delta 0.0. The verdict is inconclusive because UX evidence is protocol-only and the arms, scenarios, evaluator and audit all come from one model family. The tie is a ceiling effect: the checks do not separate the playbooks.

Read `gen-007/audit.json` (findings A1 to A8) before citing any number from this generation.

## Disclosures a reader must keep

1. The first Claude attempt (`failed/gen-007-claude-attempt-001`) was sealed and evaluated but voided before recording. Reasons: the candidate tripped the unchanged addendum lint on a negated sentence, the evaluator mis-read a results-table hook placed on a `tbody`, and the frozen text misdescribed `compare()`. It also tied on every pair. Attempt 002 was re-frozen before any new arm was written.
2. `compare()` returns `rejected` with reason `protocol_only` for protocol-only evidence. The recorder stores `inconclusive` and keeps the raw result in `metrics.raw_compare`. No gate was relaxed.
3. The addendum lint (`WEAKEN` in `principal_evolution.py`) is a regex and does not read negation. It was left unchanged. The owner may want to fix it through the normal protected-policy path.
4. The frozen criteria text says 17 mutants; the evaluator validation used 18 (m1 to m18).
5. `failed/gen-007-attempt-001` and `-002` are ChatGPT Work's earlier preserved attempts. Do not reuse their numbers.

## How to inspect it

- Private artifact-evolution viewer (not in the public dashboard): `python3 -m outer_loop.intelligence.principal_artifact_evolution --evolution outer_loop/intelligence/seed/principal-profiles/evolution --out <private dir, 0700> --live-preview`. Serve it only on 127.0.0.1. Live previews run in sandboxed iframes with no network.
- Sealed evidence per scenario: `gen-007/ARMS.json`, `arm-sources/`, `ui-evidence.json`, `ui-evidence/*.png`, `objective-results.json`, `results.json`, `decision.json`, `fies.json`, `audit.json`.
- Verify the freeze: `principal_ux_generation.verify_freeze`.

## Decision for the owner

Is a second camp-003 generation worth spending? The recommendation engine says `escalate_difficulty`. A repeat on the same style of checks and the same model family would most likely tie again. A useful second generation needs at least one of: harder scenarios that separate recovery and error behaviour, checks the authors were not told about, or an evaluator or author from a different model family or surface. Even then, UX evidence stays protocol-only unless the owner changes the evidence policy, which is outside what an agent may do.

## For a future ChatGPT Work session

1. Start from the PR branch `claude/camp003-gen007-ux`, not from the production checkout (which is still on Work's local branch `chatgpt/camp003-gen007-ux`).
2. Do not edit sealed files under `gen-007/`, `failed/` or `gen-001` to `gen-006`. Corrections go in new, labelled files.
3. Do not touch `GOVERNANCE`, the addendum lint, `compare()`, profiles in production, or the generation budget.
4. Run `python3 -m unittest discover -s tests` before proposing anything.
5. Say plainly what is not verified: no real users, no screen reader, one browser engine, one draw per arm, no variance estimate, no LAN access check.
