# Seed eval cases v0.3 (owner-confirmed subset)

`seed_eval_cases.v0.3.jsonl` = v0.2 + the project owner's decisions of 2026-11-02:
8 cases confirmed by Hendra (UX-001, FN-001, SE-SW-001, DS-001, SR-001, BS-001, LG-001, OP-001) carry
`review.human_ratified: true` and `review.human_assessment_id` (the FIES assessment of his decision).
OP-001 gains one check (arrivals 30/h exceed bottleneck B at 24/h, so the queue grows without bound).
The other 43 cases are unchanged and still candidate. This is NOT a full gold set: 8 of 51 cases were
spot-checked, and these paper tasks cannot measure a coding harness.

Rebuild/publish: `scripts/build_v0_3.py [--publish --base-dir <outer-loop-home>]` (published versions are immutable).
