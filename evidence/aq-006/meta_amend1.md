# AQ-006 Pre-registration Amendment 1

Timestamp: 2026-11-11 (after dev-stage Builder runs D*_A0 and their first scoring; before any selection or acceptance Builder run, and before any selection/acceptance artifact exists). Parent: claude/AQ-006_preregistration.md (doc hash 30006d318512d079a70a17425d5938a451029f95616c419380c206a8236a6bb5).

## Why
Dev-stage A0 (8 artifacts, scored with the frozen 10-12 behaviour checks + 10 gates) averaged 0.988: 6 of 8 artifacts scored 1.0. A saturated baseline cannot show improvement, which the task owner and the pre-registered ceiling guard (A0 mean <= 0.95) both treat as a design defect. Only dev data was observed; no selection/acceptance output exists.

## What changed (instrument only)
- tools/aq006/behavior.js now has an optional `--cross` mode adding five task-independent, WCAG-derived "house standard" checks (dimension `cross`): x_reflow320 (no horizontal scroll or clipped text at 320px, WCAG 1.4.10), x_textspacing (no clipped text under WCAG 1.4.12 text-spacing overrides), x_dark (prefers-color-scheme: dark gives a dark page with text contrast >= 4.5:1, >= 3:1 large), x_motion (no transitions/animations/smooth scrolling under prefers-reduced-motion), x_target44 (interactive targets >= 44x44 px at 390px, inline links exempt). New behavior.js sha256 71181c9e89f9b8873a39ee784e172569a3e661bca873f7b84c50995052aabc27 (commit 869f45f77f44c95a9e45783327017b4a1bff2321).
- All stages (dev re-score, selection, acceptance) are scored with `--cross`. Score formula unchanged: (checks passed + gates passed) / (checks + 10), with the 5 cross checks counted among checks.
- These checks were written from the WCAG success criteria before they were run on any artifact; their first execution was the dev round-1 re-score reported below. They are an implicit quality bar: briefs do NOT state them (same as the AQ-005 held-out gates). The question is therefore whether a playbook learned from the factory's own failure evidence teaches the Builder the unstated bar on unseen tasks.

## What did not change
Briefs and make_brief.py, all task specs and hashes (dev/selection/acceptance), arms, playbooks PB-1/N, run order, thresholds (section 9), selection rule, budget (52 planned, cap 56), the PB-2 protocol (section 6). Dev stage evidence = the same 8 round-1 artifacts, re-scored with `--cross`; no extra dev Builder calls.

## Observed after the change (dev only, informational for clustering)
With --cross, dev A0 scores: D1_r1 0.960, D1_r2 0.920, D2_r1 0.962, D2_r2 0.885, D3_r1 0.926, D3_r2 0.926, D4_r1 0.963, D4_r2 0.926; mean 0.931. Headroom exists. The ceiling guard (A0 acceptance mean <= 0.95) stays in force; if A0 acceptance exceeds 0.95 the verdict is INCONCLUSIVE_CEILING.

## Disclosure
The decision to add these checks was prompted by seeing a saturated dev baseline; the specific checks were chosen from WCAG criteria and not tuned to dev outputs. The risk that the checks align with what A0 happens to miss is acknowledged as a limitation. Score deltas are reported with and without the cross dimension (the without-cross view is exploratory).
