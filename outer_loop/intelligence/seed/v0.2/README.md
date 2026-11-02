# Seed dataset v0.2 (AI-proxy reviewed candidates)

v0.2 is the v0.1 seed (`../v0.1`, sha256 `eb24143c…`) after a two-pass review recorded in FIES. **It is not gold and not human-ratified**: every case keeps `evaluation.status = candidate_needs_human_review` and `gold_status = not_gold`, and each carries `review.human_ratified = false`.

| Reviewer | Type | Scope |
| --- | --- | --- |
| `claude-ai-proxy-curator` | AI generalist standing in for the human curator | read-through of all 51 cases |
| `deterministic-validator-v1` | script | recomputes the 6 numeric cases (UX-001, DS-002, MK-002, FN-001, FN-002, OP-001) |

Both passes flagged the same two defects, which are corrected in v0.2:

* **UX-001** check 2 called start→verify (50%) the largest relative loss; visitor→start (42% conversion, 58% loss) is larger.
* **FN-001** check 1 gave week-4 cash 51000 without saying it assumes zero week-4 receipts (61000 if the 10000 receipt repeats).

Reviewer A's other notes: BS-003 embeds a factory-specific policy as dataset truth; all 51 cases share the same five dimensions and none sets a scoring threshold; only the six numeric cases can be graded deterministically.

Published to FIES (immutable): `factory-seed-eval-cases@0.2` (51), `factory-se-pilot@0.1` (8 software-engineering probe cases), `factory-se-heldout@0.1` (7 held-out). The probe/held-out split is by `sha256(case_id)` first-byte parity (odd → probe, flipped from even only so the probe set meets the pilot plan's 8–12), disjoint by construction. **Holdout access is not enforced or logged**: the files are readable by any local process.

These cases are paper tasks (analysis and design answers), not executable repositories with tests, so they cannot measure a coding harness. The HOPT-SE-001 pilot on them is a plumbing test only.

Reproduce: `python outer_loop/intelligence/seed/v0.2/scripts/review_and_publish_v0_2.py --base-dir <outer-loop-home> [--dry-run]`. A second run refuses to overwrite. A human ratifies by publishing a later version with `review.human_ratified = true` and their own `reviewer_id`.
