# RAIB Benchmark Bridge integration runbook v1

**Start only after draft PR #106 has passed staging validation.**
This PR is a separate candidate, must not be auto-deployed as a prerequisite,
and must not modify the paused ultra-example-proj.

## Production context

- Repository: hendragon4637/outer-loop
- AI device checkout: /opt/aipc/meta-outer-loop-system
- Runtime: /opt/aipc/meta-outer-loop-system/outer-loop-home
- Runtime identity: aipc
- Benchmark branch: feature/raib-benchmark-quality-v1
- Baseline branch: master at c286d6b44da42a680def1fcbe9987f1a4d6421ec
- Strict Executor vNext lifecycle handoff stays disabled.
- No OpenCode, Promptfoo, paid Claude, local LLM inference or swap.

## 1. PR #106 dependency

Verify current status and evidence of PR #106. If its isolated suite fails,
finish that work first, not this benchmark. After #106 is merged or a stable
tested integration branch exists, rebase this branch onto the effective base
and retest against the actual source. Do not overwrite a PR #106 correction
or assert its lifecycle smoke passed merely because this benchmark passes.

## 2. Staging preparation

Use a fresh Git checkout in a temporary staging directory. Verify its exact
commit and dependencies. Never run on production catalog/checkpoint paths.
Do not copy owner-only or unlicensed assets into the source repository.

Compile:
    python -m compileall -q outer_loop/raib_benchmark.py outer_loop/raib_judged_eval.py outer_loop/raib_visual_benchmark.py tests/test_raib_benchmark.py tests/test_raib_judged_eval.py tests/test_raib_visual_benchmark.py

Focused:
    python -m pytest -q tests/test_raib_benchmark.py tests/test_raib_visual_benchmark.py tests/test_raib_judged_eval.py

Deterministic synthetic benchmark:
    python -m outer_loop.raib_benchmark

Repeat on same device and compare:
    python -m outer_loop.raib_benchmark --baseline /tmp/PREVIOUS_NEW_RUN/report.json

Full suite:
    python -m pytest -q

Actual report paths will be NEW unique /tmp directories by default.
Preserve the corpus SHA, outputs and test logs with hashes in Bridge report.

## 3. Expected acceptance (synthetic fixture only)

- Macro nDCG@3 >= 0.80, Recall@3 >= 0.70.
- Positive category hit rate = 100%, expected gap accuracy = 100%.
- Source/CAS SHA integrity = 100%, native PNG evidence bytes = 100%.
- Preview category attachments = 100%, provenance completeness = 100%.
- Unauthorized reference approvals = zero.
- Rights=false ingestion rejected and Vega external data URL rejected.
- Repeat preview pack ID stable when source and recipe unchanged.
- Latency p50/p95 and synthetic ingest throughput recorded but not gated.
- Human relevance, real native render fidelity, GUI and reviewer identity
  must be NOT_TESTED, not implied from a synthetic fixture result.

If a threshold fails, diagnose retrieval/order, source identity, artifact
evidence and measurement correctness. Do not silently lower a gate or
remove a difficult query.

## 4. Native visual and reviewed-data paths (opt-in, still staging)

Template for authentic renderer output:
outer_loop/registries/raib_visual_audit_template_v1.json.

Actual sandbox rendering must happen through the existing approved renderer
with local inline Vega/Vega-Lite data, not through this validator. Copy
vetted source, renderer-produced PNG and optional independently vetted gold
PNG into a new disposable /tmp directory. Hash each artifact and fill the
template. Validate:
    python -m outer_loop.raib_visual_benchmark --root /tmp/raib-visual-CHECK

Pixel metrics are descriptive only. A real Plannotator GUI session and
independent human semantic/legibility review remain separate recorded gates.

For real-world RAIB relevance, first freeze a catalog snapshot, choose
queries, independently grade and adjudicate blinded candidate pools,
then capture actual ranked IDs from that frozen corpus. Use:
outer_loop/registries/raib_human_qrels_template_v1.json.

Evaluate without writing to catalog:
    python -m outer_loop.raib_judged_eval --input /tmp/real-qrels.json

Unjudged top-k IDs block evaluation. That score does not confer approval;
two annotator *labels* are not independently authenticated identities.

## 5. Security and operational verification

Check that all benchmark writes are under isolated temporary directories.
Do not route any benchmark to the production reference_bank, CAS, state
databases, Plannotator, job worker, or user project. Keep backups and service
units untouched. Inspect source changes for arbitrary network access,
external chart dependencies, global data edits, symlinks and path traversal.

Compare versions of vl-convert and local Python/SQLite on the device.
Pillow is optional for gold-PNG pixel comparisons, not required for
synthetic retrieval scoring; report skips honestly.

## 6. PR workflow

Fix confirmed bugs on the SAME feature PR. Add regression tests.
Run focused and full tests. Update source-based research/spec as needed.
Confirm role and test scope remain unchanged. Report test counts, corpus
hash, source HEAD, query/metric tables, latency p50/p95, validation
category, skipped checks and blockers.

The user requested a **draft PR without deployment** during this step.
Do not merge or deploy this benchmark PR automatically based on this
specification. Bring it to validated/merge-ready and report it; a separate
explicit authorized production change can follow.

## 7. Required final report

- PR and staged HEAD; PR #106 dependency status
- Focused/full test commands and counts
- Synthetic corpus identity/size/hash and exact thresholds
- Per-query nDCG@3, Recall@3, Precision@3, MRR@3 and gap status
- Per-category preview attachments, source/derivative hash integrity
- Ingest throughput and warm-cache retrieval timing (observe-only)
- Human qrels and native-render GUI status (often NOT_TESTED)
- Security/rights/approval integrity
- Any code fixes and final PR readiness, NO deployment claim
- Clear next steps for a separately authorized real-catalog benchmark
