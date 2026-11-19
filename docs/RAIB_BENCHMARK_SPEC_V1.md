# RAIB Benchmark v1 — evidence quality and retrieval evaluation

**Status: candidate code, not run in the AI device.**
**Execution dependency: finish validation of draft PR #106 first.**
Branch: feature/raib-benchmark-quality-v1 (based on master, independent of PR #106).
Owner project ultra-example-proj and production RAIB must remain untouched.

## 1. Verified implementation context

The current master contains:
- RAIBPackages.ingest_zip/verify/search and immutable CAS + rights and PENDING review.
- ReferenceBank legacy ingest, approved-only querying, preview evidence and audit.
- search_multi groups 1–6 lexical intents, uses quoted FTS and LIKE legacy search,
  ranks candidates on probe overlap, approval and preview availability.
- prepare_thread_evidence creates immutable local preview packs; evidence
  metadata and publication read-back do not demonstrate GUI rendering.
- raib_chart_preview uses vl-convert 1.9.0, bwrap + systemd-run bounded native
  rendering; _spec rejects external URLs before rendering.
- Existing targeted unit tests validate chart input security and reference
  integrity, but do not measure graded retrieval quality or benchmarking drift.

See original source: outer_loop/raib_vnext.py,
outer_loop/raib_multi_retrieval_vnext.py,
outer_loop/reference_bank.py, outer_loop/raib_evidence_vnext.py,
outer_loop/raib_chart_preview.py.

## 2. Research and methodological decisions

| Approach | Decision | Why |
|---|---|---|
| TREC relevance grades / IR measures | Use nDCG@3, Recall@3, P@3, MRR@3 with 0–3 judgments | Separate ranking from retrieval completeness |
| Queries with no relevant results | Explicit expected-gap accuracy, null nDCG/Recall | Avoid rewarding empty retrieval as perfect graded ranking |
| Human relevance gold labels | **Future pilot**, with 2 independent annotators and adjudication | Synthetic keywords are not owner-validated relevance |
| Coverage of multi-category prompts | Measure per-category positive hit and expected-gap truth | One category should not hide another missing category |
| CAS ingestion/extraction | Verify source/content SHA and policy denial; keep PENDING | Ingestion success is not quality approval |
| Preview output | Check bytes, PNG dimensions, attachment hashes, source/recipe provenance | Metadata alone is not a viewed visual |
| Native render fidelity | Separate real Vega/Vega-Lite preview test: semantic inspection, screenshots, perceptual metrics only when gold images are independently vetted | Hash matches alone do not prove semantic or visual equivalence |
| Throughput / latency | Repeated p50/p95 with warmup and hardware fingerprint, observe-only on first run | Five short runs cannot establish robust SLA across hosts |
| Safety | No real external services, no Claude, no production writes, synthetic CC0 only | Reproducibility, quotas and attribution |
| Reporting | Source commit, golden-corpus SHA, check-level observed results, known NOT_TESTED gaps | Prevent a synthetic PASS from becoming a production-quality assertion |

Primary literature/documentation:
- NIST TREC Web Track nDCG / P@k and relevance judgments: https://trec.nist.gov/pubs/trec20/papers/WEB.OVERVIEW.pdf
- IR evaluation definitions: https://ir-measur.es/en/latest/measures.html
- NIST TEVV documentation and test-set provenance: https://airc.nist.gov/airmf-resources/playbook/measure/
- VlConvert official source and rendering capabilities: https://github.com/vega/vl-convert
- Pytest-benchmark glossary (median/variance): https://pytest-benchmark.readthedocs.io/en/latest/glossary.html
- Same machine comparison guidance: https://pytest-benchmark.readthedocs.io/en/latest/comparing.html

## 3. Versioned fixture and metric contracts

- Fixture: outer_loop/registries/raib_benchmark_corpus_v1.json
- Runner: outer_loop/raib_benchmark.py
- Tests: tests/test_raib_benchmark.py
- Commands:
  python -m pytest -q tests/test_raib_benchmark.py
  python -m outer_loop.raib_benchmark
  python -m outer_loop.raib_benchmark --baseline /tmp/earlier-run/report.json

Corpus has 6 synthetic vetted vNext packages and 2 legacy
source-derived PNG preview references. All records remain PENDING;
none becomes an approved reference. It includes 4 queries:
UI/UX, Dashboard Analytics, Character Animation, and a true expected-gap
negative query. Each positive query has fully enumerated graded qrels
for this tiny fixture. Fixed known relevant IDs are resolved at runtime
to real CAS-derived package identities.

Reports: report.json (exact metrics and gates), report.md (per-query
table), corpus_sha256.txt (fixture version pin). These are written into
a fresh /tmp directory or a caller-supplied NEW non-production path.
No file is placed into production RAIB.

**Fixed cutoff k=3.** Precision@3 always divides by 3 (TREC convention)
even when fewer than three records are returned. nDCG uses exponential gain
(2^grade - 1), discounted by log2(rank+1), normalized by ideal DCG.
Recall uses the number of known relevant records in the fully-judged
synthetic corpus. MRR is the reciprocal of the first positive result.
Queries with no positives get null relevance scores and a separate
gap-accuracy check.

## 4. Initial thresholds (synthetic pilot ONLY)

| Metric | Gate | Status |
|---|---:|---|
| Macro nDCG@3 | >= 0.80 | Fixed synthetic regression |
| Macro Recall@3 | >= 0.70 | Fixed synthetic regression |
| Positive category hit rate | 100% | Fixed synthetic regression |
| Expected negative-gap accuracy | 100% | Fixed synthetic regression |
| Visual category attachment coverage | 100% | Fixed synthetic regression |
| Preview SHA-256 integrity | 100% | Fixed synthetic regression |
| CAS/source SHA-256 integrity | 100% | Fixed synthetic regression |
| Attachment provenance completeness | 100% | Fixed synthetic regression |
| Unauthorized quality promotions | 0 | Strict |
| No-rights ingest rejected, unsafe external Vega URL rejected, PENDING excluded from approved-only | All true | Strict |
| p50/p95 retrieval, ingestion time | observe-only | Not a pass/fail gate |
| Actual Plannotator GUI or Vega semantic fidelity | NOT_TESTED | Separate real integration |
| Human-rated relevance and inter-rater agreement | NOT_TESTED | Separate owner-reviewed pilot |

These **are starter synthetic thresholds**, not empirical baselines for
the actual 264-object production CAS, retrieval users or large artifacts.
Do not use them to approve an acquisition pipeline or to claim user-visible
improvement.

## 5. Later human-judged and native evidence evaluation

After PR #106 passes staging and the benchmark PR is validated:
1. Prepare 30–50 naturally phrased real task queries covering UI/UX,
   dashboards, character/game art, documentation and long-tail gaps.
   Stratify by category, query length and lexical difficulty.
2. Build an explicit candidate pool from existing RAIB and alternatives.
   Avoid using model-generated expected hits without review. Track source,
   license, access tier, catalog SHA and original revision.
3. Have two independent human annotators assign grade 0–3 from
   blinded shuffled candidates; store disagreements and adjudicated qrels,
   corpus version and exclusions. Respect actual access tiers.
4. Evaluate separately against *frozen* corpus/checkpoint. Include
   judged-at-k percentage so unjudged results are NOT silently declared
   irrelevant; record category coverage and denied-reference leakage.
5. Native visual pilot: 5–10 vetted representative references from
   Vega/Vega-Lite, UI, 3D and video where available. Use actual supported
   renderer in bwrap, hash derivative, capture real GUI; human rating
   on chart semantics, text legibility, layout/cropping and provenance.
   Image similarity/SSIM requires controlled fonts/viewports and a
   manually vetted gold render; it is supplementary, not semantic truth.
6. Benchmark repeatability: same Ubuntu device, same code/fixtures/data
   snapshot, hardware profile, warmup, >=20 runs per latency scenario,
   p50/p95 and variability, cold/warm caches recorded separately.
   Agree on regression budget from observed distributions before
   enabling a performance gate.
7. No forced review outcomes, remote fetching, data poisoning or
   promotion. Production verification must remain read-only unless
   explicitly authorized.

## 6. Acceptance and deployment dependency

- PR #106 (factory lifecycle smoke) must be validated, and if approved
  merged, before Bridge integrates this benchmark PR.
- Rebase this branch against latest master **without losing coverage**.
- Execute focused tests and the full repo suite in disposable staging.
- Produce two runs on the same device and a baseline comparison.
- Explain any false positives, threshold failures and NOT_TESTED items.
- Keep all production service/state/GUI/approval features unchanged.
- Only merge/deploy benchmark code after separately applicable gates and
  explicit authorization; do NOT run mutating benchmark against production.
- Report any Python version, dependency or SQLite FTS5 compatibility gap.

## 7. Known boundaries

The runner uses genuine RAIB ingestion/search/evidence functions but
synthetic provenance and source-derived test PNGs. The source-copy
previews exercise attachment integrity, NOT faithful chart rendering.
Its no-rights and external chart-data cases are parser/authority checks,
not a complete adversarial security audit. A passing pilot does not
certify real Plannotator rendering, real benchmark generalization,
or actual human visual-quality improvement.
