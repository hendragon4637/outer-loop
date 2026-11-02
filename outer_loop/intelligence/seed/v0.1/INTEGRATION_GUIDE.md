# Integration guide

## Publish evaluation cases to FIES

From the repository root:

```bash
python outer_loop/intelligence/seed/v0.1/scripts/publish_to_fies.py --base-dir /path/to/factory-data
```

This publishes `factory-seed-eval-cases@0.1` as an immutable dataset version. If the version already exists, publication fails rather than overwriting it. Use a new version after curation or correction. All imported cases remain `candidate_needs_human_review` / `not_gold`.

## Graphify

Run Graphify separately against the repository and the seed corpus after reviewing privacy boundaries. Start with code-only extraction; add documentation semantic extraction only when the configured backend and data handling are acceptable. The included `factory_seed_graph.v0.1.json` is neutral interchange data, not a Graphify-native export. Keep Graphify's extracted code edges distinct from semantic/inferred links.

## OpenMetadata

The `openmetadata/seed_catalog_bundle.v0.1.json` is the source mapping for a version-pinned adapter. Before ingestion:

1. Choose and pin the OpenMetadata server/client release.
2. Map service/database/schema/assets/tags/glossary terms/lineage/quality checks to that release's supported API or ingestion connector.
3. Test idempotent upsert in a disposable namespace.
4. Register metadata and content locations/hashes; do not upload sensitive case payloads into descriptions.
5. Verify lineage direction, owner, tags, glossary and quality-test results in the UI/API.

## External benchmarks

The benchmark registry contains canonical source pointers only. Fetch a benchmark in a separate import step, pin commit/release/config/split, verify licence and terms, compute hashes, and preserve upstream attribution. Keep public dev data separate from private holdouts.
