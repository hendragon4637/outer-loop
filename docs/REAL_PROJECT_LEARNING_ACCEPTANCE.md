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
| AT-19 | Disabled mode is inert: node results, promotion record/log and ungated `promote_from_github` response are identical to pre-PR83; no git/state/DB access. |
| AT-20 | `_rails_finish` runs before capture in `promote`/`escalate`; any capture failure (bad mode, bad workspace, non-dict finding, raising capture) is contained. |
| AT-21 | Promoter refusal receipts only for `SENSOR` and `VERIFY_FAILED`, using the candidate SHA as head and merge result only as provenance. |
| AT-22 | `resume_external_review` rejects `_`-prefixed receipt keys and binds the authenticated client only from its parameter (graph and MCP, strict and non-strict). |
| AT-23 | Run-path findings are never independently attributed; `independent_review=verified` requires the server-bound key. |
| AT-24 | Timestamp- or budget-shifted retries are duplicates returning the first row; conflicting stable payload is a conflict; refused vs promoted heads are distinct. |
| AT-25 | Receipt+decision atomic (fault injection); 8 threads and 4 processes yield one receipt and one current decision. |
| AT-26 | Query returns the newest decision per receipt; cursors resolve superseded decisions; limit/status validated in store and module. |
| AT-27 | Additive migration of a master-schema DB with existing rows. |
| AT-28 | Verified receipt alone is `not_eligible`; authenticated reviewer attach with matching head and trusted budget > 0 is `candidate_eligible`; budget 0 is `not_eligible` with independent gap count. |
| AT-29 | Attach rejects wrong head, unverified/unknown receipt, unauthenticated callers, builder scope; caller-supplied independence ignored; disabled attach touches no DB. |
| AT-30 | Hardened secret screen and reference charset; `recording_failed` errors are short and path-free. |
| AT-31 | Strict lifecycle in observe mode releases the run lock and records a run receipt. |

Actual Claude Desktop agent invocation and live production FIES observation
are intentionally not performed by this PR. Those remain post-review tests.
