# Tier 1 pilots — software, UX, data science, research (2026-11-02)

Four integrated pilots from `VALIDATION_PLAN.md` ("Initial integrated pilots"). Each was authored in the Principal session and **executed/audited on the AI device** (separate machine, fresh checkout of this branch). Status against the plan's pass/fail rule: **none of the four profiles is "operational" yet** (see "What is still missing").

| Pilot | What ran | Evidence | Independent check on AI device |
|---|---|---|---|
| Software (`software/`) | BMAD spec (followed by hand; helper scripts absent) -> tests first (10 red) -> implementation -> 11 tests green -> mutation check | `spec-*/SPEC.md`, `red.log`, `green.log`, `mutation_check.py` | tests pass; 9/9 mutants killed; ruff and mypy clean; stdlib-only imports |
| UX (`ux/`) | brief -> two interactive prototypes -> Playwright task flows + axe-core (WCAG 2.2 AA + best practice) -> two defects found and fixed | `audit.mjs`, `evidence/` (re-generated on device) | 0 axe violations both variants, all flows pass, touch targets >= 44 px, no horizontal scroll. Human preference check **pending** |
| Data science (`data-science/`) | public licensed dataset (WDBC via scikit-learn, CC BY 4.0) -> notebook -> holdout + MLflow run -> permutation leakage test | `pilot.ipynb`, `evidence.json` | notebook executed twice from scratch: identical metrics; no train/test overlap; permuted-label accuracy 0.62 vs majority 0.63 |
| Research (`research/`) | Simpson's paradox / Berkeley admissions: 10 references, claim map, reproduction (pooled vs stratified, Mantel-Haenszel, Breslow-Day), qualified critique | `references.json`, `claim_citation_map.json`, `reproduction.json`, `critique.md` | 13/13 mechanical checks; sex totals match the R documentation; MH odds ratio and p-value match the standard R output as recalled (not fetched) |

## Deviations from the playbooks (recorded, not hidden)
- **BMAD spec / BMAD UX**: the skills' `_bmad/scripts` helpers do not exist in this repo, so the spec was written by following the skill by hand; `bmad-ux` (interactive, two documents) was replaced by a one-page brief.
- **MLflow**: installed on the AI device in a throwaway venv (`/home/aipc/tier1-venv`, owner approved installs); run store is `mlflow.db` + `mlruns/` in the working copy, not committed.
- **Spec Kit** excluded by owner. **Independent LLM reviewer**: none used (OpenCode free quota 429; spawning an extra reviewer agent was not requested). Independent review here means re-execution on another machine plus deterministic checks.
- Research verification levels are per reference; four of ten were read, five only as records/abstracts, one as a listing. Per-department counts were cross-checked against a textbook excerpt (rounded rates), sex totals exactly.

## What is still missing before any profile can be called operational
1. The path the plan actually tests: **Principal (Claude Desktop, human device) -> AI device worker runtime -> artifact -> Outer Loop judge**. Here the work was done by Claude in the cloud sandbox and the AI device shell, which proves the tasks and tools, not the handoff path.
2. Human review: UX preference between variants A and B; sign-off on the software PR; research critique review.
3. Outer Loop independent evaluation of the promoted artifacts (only 8 human labels exist for the judge).
4. Read-only/approval-boundary tests and rollback for the profile install review checklist (unchanged since v0.3).

Run: see each folder's checker (`mutation_check.py`, `audit.mjs`, `check_evidence.py`, `check_research.py`).
