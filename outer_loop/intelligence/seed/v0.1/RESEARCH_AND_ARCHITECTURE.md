# Factory Seed Dataset v0.1 — Research and Architecture Report

**Prepared:** 2026-10-30  
**Purpose:** Bootstrap usable knowledge and evaluation data for FIES and the factory knowledge system.  
**Scope:** 12 factory domains, cross-domain orchestration, self-improvement, metadata and provenance.

## Executive decision

Build a **federated seed corpus**, not one monolithic “knowledge dataset”. Keep five data planes distinct:

1. **Evaluation cases** — task inputs, expected outcomes, rubric, failure modes and review status.
2. **Knowledge records** — concepts, methods, tool roles, benchmark descriptions and relationships.
3. **External benchmark registry** — canonical source pointers, intended use and rights-review state; raw external data is imported only after licence and provenance checks.
4. **Operational evidence** — FIES events, run traces, assessments, experiment results and approvals.
5. **Metadata/lineage graph** — descriptions and relationships among datasets, runs, tools, methods and artifacts.

The package contains real, non-empty bootstrap data: **51 original evaluation candidate cases**, **71 knowledge records**, **24 external benchmark source records**, a neutral knowledge graph, and an OpenMetadata-oriented metadata/lineage bundle. It does not falsely claim third-party benchmark contents have been downloaded or that authored rubrics are expert-approved ground truth.

## Findings on the proposed tools

### Graphify

Use Graphify for **repository and document structure intelligence**: code symbols, imports/calls/inheritance, cross-file relationships, documentation references and navigable graph queries. Its public project describes deterministic local AST extraction for code and a semantic pass for non-code content, with extracted vs inferred edges. It emits `graph.json`, `GRAPH_REPORT.md` and an HTML graph. This is useful for understanding the factory codebase and mapping dependencies, but it is not the authoritative dataset catalogue, event store, rights registry or benchmark gold-label system. Semantic extraction of documents may involve a configured model/backend; keep sensitive material out or use code-only/local modes.

### OpenMetadata

Use OpenMetadata as a **metadata governance/catalogue plane** if the factory needs searchable ownership, domains, glossary terms, tags, lineage, quality tests, usage and lifecycle. It supports metadata ingestion from assets and pipelines, lineage, profiling and tests. Store actual dataset bytes in versioned files/object storage; store FIES events and assessments in FIES; register metadata and lineage in OpenMetadata. The included bundle is a neutral mapping specification, not a claim that its JSON is a direct import payload for every OpenMetadata release. Pin the target version and use a custom ingestion adapter/API.

### DataHub

DataHub is a credible alternative metadata graph/catalogue with push/pull ingestion and metadata change proposals. Do not deploy both OpenMetadata and DataHub at the beginning. Select one metadata control plane after a small proof of concept using the same three seed assets and lineage use cases. Given the user's explicit interest in OpenMetadata, this seed package prepares an OpenMetadata mapping first.

### Other components and recommended responsibilities

- **FIES:** canonical factory execution/evaluation evidence, assessments, experiments and human approvals.
- **OpenLineage:** standard event vocabulary for runtime job/run/dataset lineage; emit from ingestion and evaluation pipelines where feasible.
- **DVC:** version large data and experiment artifacts while keeping small manifests in Git. It complements Git rather than replacing it.
- **Hugging Face Datasets:** discover/load public datasets and retain upstream cards/configuration; never infer rights from availability alone.
- **Label Studio or Argilla:** human review and annotation interface; keep reviewer identity/expertise, blind assignment, revisions and adjudication in the record.
- **Great Expectations or equivalent checks:** schema, null, uniqueness, distribution and contract checks; not a correctness oracle.
- **MLflow:** optional experiment/model tracking for data-science workflows; not the general factory event ledger.
- **Zenodo / Dataverse:** optional external deposit/repository for research datasets and reproducibility packages; not the internal live catalogue.
- **Zotero:** literature/reference management; not a replacement for full-text rights or data lineage.
- **Open Science Desktop:** optional human-facing analysis workbench; not FIES or the metadata registry.

## What data is included

### 1. Evaluation casebook

`datasets/seed_eval_cases.v0.1.jsonl` contains 51 authored scenarios across all 12 domains plus cross-domain factory capabilities. Each record includes a stable ID, domain, capability, realistic input/scenario, expected acceptance checks, explicit “must not” failure modes, evaluation dimensions, and provenance. Every case is marked `candidate_needs_human_review` and `not_gold`. Use them immediately for dry runs, routing tests, schema tests and rubric review; do not use their proposed expectations as validated gold labels until a qualified reviewer approves them.

### 2. Knowledge corpus

`datasets/seed_knowledge.v0.1.jsonl` includes domain definitions, tool capability/limitation descriptions, benchmark descriptions, and factory concepts such as goal convergence, provenance, independent evaluation, disagreement, holdouts, licensing and controlled self-improvement. These are bootstrap knowledge records, not a complete textbook corpus.

### 3. External benchmark registry

`registries/benchmark_sources.v0.1.json` catalogs 24 candidate public benchmarks with canonical source links, domain, intended use and rights-review notes. Prioritize a balanced portfolio rather than importing everything:

- Software engineering: SWE-bench Verified, SWE-bench Pro.
- Data science: DS-1000, DiscoveryBench.
- Scientific research: SciAgentArena, AstaBench components (DS-1000, LitQA2, PaperFindingBench, DiscoveryBench).
- Tool/agent workflows: GAIA, BFCL, WebArena, BrowserGym/MiniWoB, OSWorld, τ-bench.
- Safety: AgentDojo.
- Finance: FinQA, ConvFinQA, FinanceBench.
- Legal: LegalBench, CUAD.
- Broad reasoning: GPQA, MATH, MMLU-Pro (supporting signals only).

Use benchmark-specific split/environment instructions and record the exact upstream commit/release, config, license, task IDs and checksums. Keep public development data separate from private internal holdouts. Never merge all tasks into one undifferentiated score.

### 4. Knowledge graph seed

`graph/factory_seed_graph.v0.1.json` contains nodes and edges derived from the included seed records and factory architecture. It is a **neutral interchange graph**, not a native Graphify export. Edges have provenance and confidence. Graphify can separately build a code graph from the repository and docs; link its output to these stable IDs after validating the native schema/version. Do not silently merge inferred semantic edges with extracted code facts.

### 5. OpenMetadata seed bundle

`openmetadata/seed_catalog_bundle.v0.1.json` and `assets.csv` describe service/database/schema/assets, glossary terms, quality checks and lineage. Treat these as an ingestion adapter input. Map to the exact OpenMetadata entity schemas for the pinned release, test idempotent upsert and avoid placing sensitive record contents in metadata descriptions.

## Recommended ingestion priority

**P0 — use immediately:** the included authored casebook and knowledge corpus; run schema/routing smoke tests; curate 10–15 cases with human reviewers.  
**P1 — external benchmarks:** ingest small, domain-relevant public slices after rights review: SWE-bench Verified (software), DS-1000 (data science), SciAgentArena/AstaBench (research), BFCL/GAIA (tool use), AgentDojo (security), FinQA (finance), LegalBench (legal).  
**P2 — internal factory traces:** instrument goal versions, routing decisions, tool calls, artifacts, evaluations, promotion, Outer Loop findings, user feedback and downstream outcomes. Redact secrets and personal data at capture time.  
**P3 — expert annotation:** blind independent review; classify disagreement; adjudicate only where justified; retain minority positions and uncertainty.  
**P4 — domain expansion:** add task-specific reference datasets and validated examples for UX, marketing, education, engineering, operations and multimedia.

## Dataset design and integrity policies

- Separate train/dev, validation, and restricted holdout. Public benchmark tasks are not a secret test set.
- Every imported item must carry upstream source, release/commit, task ID, licence/terms, retrieval time, checksum, transformations and split.
- Do not copy full papers, contracts, websites or commercial datasets into the seed corpus unless redistribution rights are clear. Metadata-only references are safer when rights are uncertain.
- Keep raw, normalized, annotated and adjudicated layers separate. Never overwrite a published dataset version; create a new version.
- Distinguish external gold labels, deterministic expected outputs, expert-reviewed labels, LLM-generated proposals and synthetic cases.
- Agreement is not correctness. Use Krippendorff's alpha or other agreement metrics only when the scale/design assumptions fit; preserve substantive disagreements.
- Do not let the candidate being evaluated modify the evaluator, rubric, holdout or release controls.
- Use model graders only after calibration against human labels; evaluate graders as systems in their own right.
- Avoid bulk synthetic data generation as a substitute for real tasks. Use synthetic cases for rare edge conditions, with independent review.

## Why not ingest every dataset at once?

A large pile of heterogeneous records creates apparent scale but weak evaluation. Benchmark task formats, environments, licences, label semantics and contamination risk differ. A smaller, balanced, version-pinned suite with clear scoring is more useful than a massive uncurated dump. OpenAI's evaluation guidance recommends task-specific datasets, logging real cases, edge-case coverage and calibrating automated graders against human feedback.

## Suggested initial operating stack

| Concern | Recommended starting point | Authority boundary |
|---|---|---|
| Raw seed/eval data | JSONL + immutable versioned files | Dataset bytes live here |
| Operational events/assessments | FIES SQLite WAL + append-only records | Canonical factory evidence |
| Source code graph | Graphify, code-only first | Derived graph; source repo remains truth |
| Dataset metadata/catalogue | OpenMetadata POC | Metadata plane, not content store |
| Runtime lineage | OpenLineage-compatible events | Run/job/dataset edges |
| Large data versioning | DVC when needed | Git tracks manifests; DVC tracks payloads |
| Human annotation | Label Studio or Argilla, selected later | Annotation UI; FIES stores adjudication |
| Analysis | Open Science Desktop / Python / DuckDB | Workbench, not registry |

## Known limitations of v0.1

- Evaluation cases are original authored seed candidates, not expert-validated gold.
- Third-party benchmark records are catalogued but **not downloaded** in this package; no external dataset licence is presumed.
- No OpenMetadata server was available here, so API ingestion was not executed.
- No Graphify binary was installed here; the neutral graph is not presented as Graphify's native output.
- The knowledge graph contains curated relationships, not complete repository AST extraction.
- This package does not create a private holdout or imply statistical validity from case counts.

## Sources and research notes

- Graphify project: https://github.com/Graphify-Labs/graphify — local AST graph for code, semantic extraction for non-code, extracted/inferred edge distinction.
- OpenMetadata project: https://github.com/open-metadata/OpenMetadata — metadata, governance, lineage, quality, glossary and ingestion.
- OpenMetadata ingestion docs: https://docs.open-metadata.org/v1.13.x-SNAPSHOT/connectors/ingestion
- DataHub ingestion architecture: https://docs.datahub.com/docs/architecture/metadata-ingestion
- OpenLineage: https://openlineage.io/ and https://openlineage.io/docs/spec/facets/job-facets/
- DVC: https://doc.dvc.org/user-guide and https://doc.dvc.org/start
- Hugging Face dataset cards: https://huggingface.co/docs/hub/main/datasets-cards
- OpenAI evaluation best practices: https://developers.openai.com/api/docs/guides/evaluation-best-practices
- OpenAI agent evals: https://developers.openai.com/api/docs/guides/agent-evals
- W3C PROV-O: https://www.w3.org/TR/prov-o/
- SWE-bench Verified: https://huggingface.co/SWE-bench
- SWE-bench Pro (ICML 2026): https://proceedings.mlr.press/v306/deng26f.html
- DS-1000: https://ds1000-code-gen.github.io/
- SciAgentArena: https://sciagentarena.github.io/
- AstaBench: https://allenai.org/asta/bench
- FinQA: https://finqasite.github.io/index.html
