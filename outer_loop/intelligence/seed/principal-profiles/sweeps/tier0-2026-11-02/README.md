# Tier 0 sweep — one small task per Principal domain profile (2026-11-02)

**Question tested:** can the Principal (Claude Desktop, human device) route a small task in each of the 12 domains, produce a durable handoff, apply the playbook's method or its stated fallback, and return an artifact that an independent check can examine?

**Not tested:** profile quality (one run per domain is an anecdote), fresh-session lazy loading (all 12 ran in one session), real worker runtimes (Antigravity / ChatGPT / OpenCode were not used; the worker was Claude in the Principal's own session, labelled as such), or depth of the heavy skills (BMAD UX, product-management, marketing plugins were visible and deliberately not invoked; Tier 1 invokes them).

## Method
1. Task = each domain's `-001` seed case from `factory-seed-eval-cases@0.3` (8 human-ratified, 4 candidates: MK, ED, EN, MM).
2. `build_handoffs.py` generates `<domain>/handoff.json` from the seed case plus the Core "durable handoff minimum".
3. One `artifact.md` per domain (SE also has `code/`: buggy original, patch, tests).
4. `check_artifacts.py` runs 122 deterministic checks (arithmetic, required elements, forbidden content, code behaviour incl. proof that the regression assertion fails on the original handler). Mutation tests in `tests/test_principal_tier0_sweep.py` prove the checks can fail.
5. `HUMAN_REVIEW_PACKET.md` lists what only a human can judge. A mechanical pass is necessary, not sufficient.

## Limits to keep in mind
- The checker was written by the same agent that wrote the artifacts. Three checker bugs were fixed after the first run (a too-strict "Worker:" match, a missing multiline flag, a Bloom label `(remember/understand)` counted as an outcome verb); no artifact text was changed to satisfy a check.
- Regulated domains (finance, legal, engineering) are drafts for qualified review.
- No model grader was available (OpenCode free quota 429); the Outer Loop judge has only 8 human labels.
- ECC hooks fired in the Principal session (Fact-Forcing Gate); they added friction, not content.

Run: `python3 build_handoffs.py && python3 check_artifacts.py` (stdlib only).
