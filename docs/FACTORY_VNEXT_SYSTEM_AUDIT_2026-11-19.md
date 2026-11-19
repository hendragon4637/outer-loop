# Outer Loop system audit and vNext gap closure — 19 November 2026

**Scope:** private repository hendragon4637/outer-loop, read-only master
inspection with proposed feature changes on a separate branch. Live AI-device
runtime was NOT inspected by this audit. This report must not be represented
as an E2E acceptance certificate, independent review or deployment receipt.

## 1. Decision summary

The factory already has substantial core infrastructure. The highest-impact
missing usability layer is **Principal discipline plus a unified RAIB evidence
experience**, with a traceable controlled Executor -> factory transition.

Recommended changes (this PR implements initial bounded versions):

1. MCP-first Principal operating contract in project instructions and as a
   read-only discoverable MCP tool.
2. Gated Executor lifecycle handoff: verify existing graph/run, queued job
   identity, actual worktree commit, immutable evidence and explicit gate
   receipt before calling factory run_resume. Do not infer gate PASS from
   Executor SELF_EVALUATED_PASS.
3. RAIB source-derived package extraction receipts: verify immutable CAS,
   summarize member types/dimensions, GLTF structure and optional ffprobe
   facts; report original vs derivative provenance and review status.
4. Multi-intent lexical retrieval across original RAIB, legacy vNext FTS5
   and package FTS5, with per-category coverage and quality states.
5. Plannotator-ready evidence packs with actual verified preview attachments,
   category coverage, provenance and read-back receipts.
6. README/operating docs and tests, deployed only after Bridge E2E checks.

## 2. Repo inspection and implementation evidence

| Observed master component | Actual responsibility | Not demonstrated |
|---|---|---|
| outer_loop/mcp_server.py | init_project; northstar_edit; backlog/draft tools; run_start/run_resume/status/eval; reference tools; executor_vnext_enqueue/status | One guaranteed comprehensive cross-stage automation |
| outer_loop/executor_vnext.py | Native Claude Code subprocess, bounded job, self-eval, evidence capture and publication | Direct automatic run_resume or independent PASS |
| outer_loop/jobstore.py / job_worker.py | Durable leases, idempotent job queue, worker allowlist | Factory acceptance by job completion alone |
| outer_loop/executor_evidence.py | Hashed evidence, Plannotator send_message and read_thread confirmation | GUI evidence rendered correctly or independently reviewed |
| outer_loop/raib_vnext.py | Immutable ZIP and member CAS, SHA verification, package/derivative records and FTS5 | Semantic multi-category search or unattended ingestion for all source families |
| outer_loop/raib_preprocess_vnext.py | Native Pillow, FFmpeg and Blender previews, pending derivative registration | Full content interpretation or automatic human quality approval |
| outer_loop/reference_bank.py | Existing rights-aware RAIB v3 query/preview/materialize/bundle | Multi-intent retrieval across all three search paths |
| README.md (before PR) | Historical factory architecture, code basis 13 Nov at 351b375 | Deployed vNext Executor/RAIB pipeline, PRs #99-102, current tool route |

**Reported production canaries from the prior Bridge session** (not
independently rerun here): master 1e8350dee16e52f1912cdfbbf6a242e08c6f5186
deployed, job creation from registered Plannotator thread, duplicate dispatch
suppression, native headless Claude Code repair/resume and source evidence
publication. Separate Quaternius 63-member package ingestion, preview creation,
and 201 legacy CAS references verified. These are concrete vertical slices,
not proof of full factory project lifecycle or independent visual quality.

The user's current ultra-example-proj manifest is owner-review pending:
sha256 3f13dc61bc0ba102fa1001ffca9cb9ecce6853cbffc286032b10b5f8686bb90f.
Its Plannotator thread, Git state and approval must remain untouched.

## 3. Research validation — why the proposed changes are appropriate

### Tool choice and orchestration

The Model Context Protocol specification describes tools with discoverable
names, schemas and structured results; an application still decides whether
and when to invoke them. Anthropic's published agent-tool design guidance
recommends task-oriented, clear tool boundaries. Therefore the contract has
to be visible in Claude Desktop Project instructions, supported by accurate
MCP descriptions and reinforced by factory gate checks. It is NOT enforced
merely because a file in this repository says MCP-first.

Sources:
- https://modelcontextprotocol.io/specification/2025-11-25/server/tools
- https://www.anthropic.com/engineering/writing-tools-for-agents

### Durable transitions and idempotency

Microsoft's transactional-outbox architecture recommends atomic state/outbox
writes and idempotent consumers for at-least-once delivery. Current durable
jobstore and Plannotator dedup are useful foundations. Introducing a new job
queue would increase risk; connect the existing job result to the real graph
instead, with a separate attested transition and persistent graph checkpoint.
The proposed transition is synchronous and opt-in to prevent unreviewed
automatic quality acceptance. A future no-human-at-all transition needs a
trusted independently produced gate receipt, replay/fence tests and replay
after worker crash.

Sources:
- https://learn.microsoft.com/en-us/power-platform/architecture/reference-architectures/transactional-outbox-pattern
- https://learn.microsoft.com/en-us/azure/architecture/databases/guide/transactional-out-box-cosmos

### Retrieval recall and evidence completeness

SQLite FTS5 supports ranking via bm25 and logical query syntax; a space-
separated query is generally an AND of phrases. The existing package/legacy
search implementation concatenates quoted terms, which can yield no result
for composite requests even if related references exist. A bounded union of
separate intent probes improves recall without adding an embedding service.
This is lexical expansion, NOT semantic or vector ranking. Track coverage
per explicitly requested category and compare quality state.

Source: https://www.sqlite.org/fts5.html

### Source provenance and untrusted input

W3C PROV-O distinguishes source entities, derivation activities and generated
entities. RAIB already records original archive/member hashes and derivative
recipes; extraction receipts should preserve them as distinct objects and
never declare generated content to be the source.

OWASP RAG security guidance treats retrieved content as a separate trust
surface. Source files and extracted text must never become instructions to
Claude. Preview integrity, rights checks, bounded native operators, no
untrusted executable launching, and separate review are necessary.

Sources:
- https://www.w3.org/TR/prov-o/
- https://cheatsheetseries.owasp.org/cheatsheets/RAG_Security_Cheat_Sheet.html
- https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html

## 4. Proposed contract and supported behavior

### Principal MCP routing

- Inspect factory records and the existing Plannotator project thread.
- Register North Star / task spec through factory tools; never substitute a
  standalone Markdown manifest for authoritative factory registration.
- Search all RAIB reference intents and present authentic previews, source
  hashes, quality status and gaps before deciding a final selection.
- Run_start before Executor; owner approves the exact manifest.
- Enqueue exactly one Executor durable job; preserve its job/thread IDs.
- Check actual test evidence and worktree HEAD; use the gated handoff tool.
- Follow any remaining evaluation, review or integration interrupts.
- No bypass via AI-device-shell when a controlled MCP operation exists.

### Executor lifecycle

The new executor_vnext_lifecycle_status is read-only and confirms the job's
queued/done status, the target run-N worktree, and graph phase.
executor_vnext_lifecycle_handoff is opt-in via
OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT=1 and requires:
- authenticated factory-builder role,
- durable completed Executor vNext job bound to factory run-N,
- run graph paused at await_inner_loop,
- actual matching reviewed HEAD commit SHA,
- immutable Executor EvidenceRun manifest SHA-256 and verified file contents,
- explicit owner approval reference and actual test gate evidence reference,
- passed/failed gate declaration (not inferred from an LLM self-report),
- existing graph resume_run validations and pinned runtime guard mode.

The graph may subsequently pause at evaluation plan or independent review.
This is **not** autonomous post-job transition, cross-service transactional
outbox or independent review. Do not use this tool to bypass owner gates.

### RAIB extraction and presentation

The new source extraction receipt is deterministic and report-only by
default. It verifies each member against the CAS and lists:
original package/source identity, revision, archive hash, member hashes,
type and bytes, dimensions for supported image headers, glTF structural
counts, optional ffprobe video metadata, preview derivative recipe hash,
quality statuses and explicit incomplete/not-evaluated fields.

No OCR, speculative captions, unrestricted Python/Blender scripts or
untrusted file execution are added. Existing native renderers remain the
proper way to generate new image previews. The source extraction receipt
can be stored in private runtime state without touching CAS originals.

The multi-intent retriever returns a **separate category section** even on
zero results. Each category has explicit probes, candidate IDs, source,
quality state, preview records and coverage.
The evidence pack publishes bounded verified real previews, not stock
images. It does not assert GUI rendering until a separate native GUI check.

## 5. Explicit non-goals / remaining gaps

- **No new source crawlers** for the original nine suggested RAIB sources.
- **No embeddings/vector model**; multi-intent expansion is lexical.
- **No automatic review approval** of references or generated derivatives.
- **No unreviewed Executor self-PASS -> factory passed-gate conversion.**
- **No automatic full evaluator completion**, independent review, Git merge
  or production deployment.
- **No guaranteed Claude Desktop tool-selection obedience**; install Project
  instructions and verify real operation.
- **No claim that a Plannotator attachment appears visually** until observed
  through GUI on the production AI-device display.
- **No E2E deployment certification** from this GitHub-only development step.

## 6. Acceptance tests for the Bridge (staging -> production)

1. Read master and branch SHAs; clean worktree; back up catalog/checkpoints.
2. Compile all changed modules and run targeted/full repo tests.
3. Confirm no production runtime files are tracked by Git.
4. Run offline multi-category UI/UX + analytics query; verify BOTH distinct
   category sections, with existing real sources, honest missing coverage.
5. Verify preview hashes and actual image attachment in Plannotator GUI; read
   the message back and check per-category source provenance. Pending is clear.
6. Run extraction on a copied small vetted package: no original mutation,
   correct member metadata, deterministic receipt hash and no auto promotion.
7. Exercise lifecycle status on an existing completed, non-production canary.
   Test rejection of queued job, workspace target, wrong commit, wrong
   evidence hash, non-matching graph stage and disabled feature flag.
8. In staging only, use a purpose-built new factory run and verified gate
   to exercise the authenticated handoff. Check graph outcome/interrupt.
9. Simulate repeat handoff/restart; no duplicate run_resume transitions.
10. Inspect access enforcement and shell fallback; verify no auto-dispatch
    of ultra-example-proj, no Claude usage by the validation harness.
11. Verify real production service state and zero swap; stage a rollback plan.
12. Merge/deploy only with authorized approval and observed gate evidence.
13. Publish final acceptance (and any shortcomings) in a separate deployment
    thread; leave the user's paused project thread intact.

## 7. Status and truthfulness

PR source files and unit-test definitions are **development artifacts**,
not proof of a successfully deployed system. The Bridge must record test
results, service status, commit hashes, screenshot/preview evidence and
negative findings. A failure or unsupported transition must remain visible.
