# Factory Seed Dataset v0.1

This is a populated bootstrap corpus, not an empty template.

## Contents

- `datasets/seed_eval_cases.v0.1.jsonl` — 51 task records across all factory domains.
- `datasets/seed_knowledge.v0.1.jsonl` — 71 domain/tool/concept/benchmark knowledge records.
- `registries/benchmark_sources.v0.1.json` — 24 candidate public benchmark source records (catalogue only; raw third-party data is not included).
- `registries/tool_ecosystem.v0.1.json` — tool roles and limitations.
- `graph/factory_seed_graph.v0.1.json` — neutral graph of seed concepts, assets and relationships.
- `openmetadata/seed_catalog_bundle.v0.1.json` — metadata/lineage mapping bundle for an OpenMetadata adapter.
- `openmetadata/assets.csv` — simple asset inventory.
- `schemas/seed-eval-case.schema.json` — case schema.
- `scripts/validate_seed.py` — standard-library validator.
- `RESEARCH_AND_ARCHITECTURE.md` — research findings, tool selection, integration and data policy.

## Validate

```bash
python scripts/validate_seed.py
```

## Critical interpretation

The authored cases are useful starting test inputs and candidate rubrics, **not expert-approved gold labels**. Human review must approve them before they count as gold. External benchmark URLs are references; the actual upstream benchmark content must be separately fetched, pinned, licence-checked and recorded.

## Integration

The `openmetadata` folder is a neutral seed mapping. It is not a direct API dump for all OpenMetadata versions. Graph JSON is a neutral graph interchange file, not Graphify's native export. Use Graphify separately on the source repository and map stable IDs after validating its schema.

See `INTEGRATION_GUIDE.md` for FIES publishing, Graphify and OpenMetadata integration steps.
