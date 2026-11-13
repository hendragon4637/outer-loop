# Real-project learning acceptance matrix

| ID | Result in this PR |
|---|---|
| AT-01 | Gated promotion success is unchanged; observe/enabled records only after verification. |
| AT-02 | Sensor/verification rejection remains authoritative; no false success receipt. |
| AT-03 | Full lifecycle hook is at terminal promote/escalate nodes; existing strict lifecycle regression remains applicable. |
| AT-04 | Direct promotions use `source_kind=promotion`; no run ID is forged. |
| AT-05 | Unique replay keys deduplicate exact retries and reject conflicts. |
| AT-06 | Independently grounded verified defect plus trusted budget can be eligible. |
| AT-07 | Clean passing delivery is not eligible. |
| AT-08 | Missing evidence stays empty/unknown/not-run or escalates for incomplete provenance. |
| AT-09 | Caller labels alone are not independent; authenticated reviewer identity is attached server-side. |
| AT-10 | Policy is code-owned and content-hashed; artifacts cannot change it. Existing frozen mechanisms remain separate. |
| AT-11 | No experiment is launched, so existing rails remain the only launch/admission path. |
| AT-12 | Read-only keyset-paginated MCP query returns source provenance and safe references. |
| AT-13 | Default is disabled; observe mode records only. |
| AT-14 | Evidence summary rejects declared test-count divergence. |
| AT-15 | Store failure is visible and nonblocking to product delivery. |
| AT-16 | Every handoff says launch and production-playbook promotion are unauthorized. |
| AT-17 | New runtime module has no subprocess, OpenCode, Promptfoo, or model path. |
| AT-18 | Offline test covers successful gated promotion, rejected promotion, receipts and query. |

Actual Claude Desktop agent invocation and live production FIES observation
are intentionally not performed by this PR. Those remain post-review tests.
