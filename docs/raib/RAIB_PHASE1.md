# RAIB Phase 1 staging integration

Status: **staging only; production pending Principal/owner approval**.

`outer_loop.reference_bank.ReferenceBank` provides a narrow read-side reference bank that reuses the factory's Python/SQLite and MCP conventions without adding an orchestrator or production service. Canonical originals are content addressed under `objects/sha256/<prefix>/<digest>`. The SQLite catalog, previews, materializations, and FiftyOne view are rebuildable; actual source bytes are authoritative.

## Security and authority

- Ingest requires explicit retention/preview rights and an independently verified source digest.
- Files are never executed. ZIP inspection rejects traversal, absolute paths, symlinks, member excess and expansion excess.
- Discovery does not grant retrieval. `evaluator_only` is omitted for ordinary Principals.
- Principal read tools return metadata and bounded preview bytes. Original materialization requires an authenticated `factory-builder` role in strict HTTP MCP mode and writes a digest-verified, read-only, TTL-scoped copy.
- Evidence bundles remain `PENDING`; Phase 1 cannot approve lessons, Gold cases, or REA extraction.
- Retrieval attempts are audited in the staging catalog.

## MCP tools

- `reference_search`
- `reference_get`
- `reference_preview`
- `reference_evidence_bundle`
- `reference_materialize` (authenticated builder only in strict mode)

The production factory remains unchanged until a separate merge and deployment approval. Claude Desktop client discovery has not been claimed; only a simulated stdio MCP client on Ubuntu was tested.

## Staging layout

The evidence implementation used `/home/aipc/raib-phase1/staging/bank`. Rollback is branch/worktree removal plus removal of the isolated staging root after evidence retention approval. No production database migration exists in Phase 1.
