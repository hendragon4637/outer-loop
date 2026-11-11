# AQ-006 selection stage result (pre-registered rule applied)

Scored on device with behavior.js 71181c9e… (--cross), score6.py, sealed tasks_sel.json 8fd35ec5…, artifacts hashed from evidence branch evidence/aq-006-run (commit 5ec78f73…). Evidence class: internal, non-blind, non-isolated.

| task | A0 (no playbook) | A1 (PB-1) | A2 (PB-2) |
|---|---|---|---|
| S1 responsive nav | 0.963 (x_dark) | 0.963 (x_dark) | 1.000 |
| S2 form validation | 0.815 (summary, fix_updates, x_dark, x_target44, G7) | 0.852 (summary, fix_updates, x_dark, x_target44) | 1.000 |
| S3 search states | 0.963 (x_dark) | 0.963 (x_dark) | 1.000 |
| S4 sortable table | 0.926 (x_dark, x_target44) | 0.963 (x_dark) | 1.000 |
| mean | 0.917 | 0.935 | 1.000 |

Rule: PB-2 selected if selection mean >= A0 + 0.03 and no task worse than A0 by 0.05. PB-2: +0.083 vs A0, no task worse -> **PB-2 SELECTED, frozen** (sha256 53f0236be463a4c592e74ca46eb9479ef3f7a80b01b83a83e90c47371b6e91e7). PB-1: +0.018 vs A0, below the +0.03 margin, so PB-1 does NOT meet the rule.
Hash check: Builder-reported hashes equal the recomputed hashes for all 12 selection artifacts (compared at collection).
Observations (seen examples, not generalization evidence): no Builder in any arm rendered the page (all self-reports say not browser-tested); A2 builders re-read code against the playbook. S2 failures in A0/A1 were the error-summary heading text and the count update on fix.
Acceptance stage proceeds unchanged with all four arms.
