# Documentation research and verification — 2026-11-13

## Repository facts inspected

- `hendragon4637/outer-loop`: private repository, default branch `master`, source head `351b375d6d29aaa8e15d362b5661fb26590aabbc`.
- Root `README.md` was absent. `outer_loop/README.md`, `DELIVERY_README.md`, and `.env.example` retain historical OpenCode/Promptfoo guidance; current operating constraints prohibit those paths.
- `docs/REAL_PROJECT_LEARNING_SPEC.md` describes learning modes, receipts, reviewer-only findings, deterministic eligibility, and **no automatic experiment launch**.
- `docs/REAL_PROJECT_LEARNING_CORRECTIVE.md` records known limits involving reviewer custody, evidence refs, migrations, pagination, and findings amendments.
- `docs/FR-001_frozen_review.md` details same-host credential risk and an owner-held signature design; the document's existence does not establish independent deployed custody.
- `outer_loop/quality_graph.py` supplies workflow interrupts but launches no agents itself. `outer_loop/intelligence/principal_evolution.py` keeps experiments separate from production.

## Operator-reported, not independently retested

- AI device reportedly deployed `351b375` in observe mode, budget zero.
- 715 tests passed, 2 skipped; production learning receipts/decisions reportedly zero at last observation.
- PrivasiSiap promoted at `d9bbbe9`, with 56 unit tests and a final reported 22/22 browser tests; earlier evidence HTML still reports 20/20.
- PDP-EXP-001 was preregistered but not launched in the last provided checkpoint.

## External platform/security documentation

- GitHub Mermaid support: https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams
- GitHub Pages visibility: https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site
- OWASP DOM-based XSS guidance: https://cheatsheetseries.owasp.org/cheatsheets/DOM_based_XSS_Prevention_Cheat_Sheet.html

This documentation did not fetch live production FIES, reviewer keys, current schedules, or site configuration. Do not interpret a static dashboard as a live system-health claim.
