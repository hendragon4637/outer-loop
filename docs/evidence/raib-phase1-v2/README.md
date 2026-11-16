# AI Factory RAIB Phase 1 v2 — Acceptance Report

## Verdict

**PASS IN STAGING / DRAFT PR ONLY.** No production deployment or merge was performed.

## Baselines

- GitHub master audited: 5debf48fcc7644293cb9833b0b3919bd98989063 (includes merged PR #89)
- Production checkout observed: fb591dfd4705ba8405caac2c899b5a3e06f77811 and left unchanged
- Isolated worktree: /home/aipc/raib-phase1-v2/worktree
- Isolated bank: /home/aipc/raib-phase1-v2/staging/bank

## Acceptance results

- Accepted real artifacts: **102** across **17** domains
- Canonical object integrity: **102/102** SHA-256 checks passed
- Prior Phase 1 preservation: **PASS**
- Replayable native validation contracts: **24 across 12 domains**; extraction-ready v2 candidates: **88**
- Idempotency: **PASS** (three repeated imports, no row increase)
- Role and evaluator isolation: **PASS**
- Retrieval latency: search p50 18.73 ms / p95 23.99 ms; preview p50 3.04 ms / p95 4.90 ms
- Plannotator: **38 attachments**, 34 visual cards, persisted across restart; thread msg_01M7JCX814TKA2K65T4HTZS5GC
- FiftyOne: v1.22.1, **34 samples / 17 domains**, on-demand loopback service stopped after test
- Full regression: **733 passed, 2 skipped, 24 subtests passed**; 166,848 KB peak RSS
- Swap: **0 kB throughout final checks**

## Rights remediation

Two acquired 3D sources were excluded after evidence review: one Poser EULA asset and one asset containing CC BY-NC material. Rejection reasons remain in SOURCE_REGISTER.csv and RIGHTS_REMEDIATION.json. Final accepted count remains above gate.

## Client truthfulness

Plannotator and FiftyOne browser tests were executed against live AI-device loopback services through the connected Playwright client. Actual Claude Desktop retrieval was **NOT VERIFIED**. REA extraction was **NOT RUN**; the queue is candidate-only.

## Rollback

Delete the isolated /home/aipc/raib-phase1-v2 tree only after evidence approval; close the draft PR/branch if rejected. Production needs no rollback because it was not modified.
