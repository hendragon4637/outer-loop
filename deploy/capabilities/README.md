# Factory Capability Infrastructure v1

This is a deterministic execution layer for the existing Claude Desktop Principal.
It is not an orchestrator and performs no local LLM inference.

## Interfaces

The existing factory MCP exposes `capability_list`, `capability_status`,
`capability_execute`, and `capability_artifact_lineage`. Execution is an
explicit allowlist, resolves input under one project workspace, clears inherited
credentials, records content-addressed output, and appends a canonical FIES event.
Strict HTTP mode requires the builder role for execution; reviewer credentials
are read-only.

## Install and rollback

Run `deploy/capabilities/install-v1.sh`. Tools are isolated under
`/opt/aipc/factory-capabilities/v1`; no listener is installed. To roll back,
stop capability calls, move that directory to a dated quarantine path, and
redeploy the previous factory Git SHA. Artifact/FIES evidence is retained.

## Deferred

Docling awaits a table-quality/CPU benchmark against MarkItDown. Crawl4AI and
browser-use duplicate Playwright/SearXNG for v1. Glovebox requires a separate
desktop-isolation review. Graphify requires verified license/non-LLM behavior.
RAGFlow duplicates Chroma/Neo4j/OpenMetadata/MinIO/FIES at substantial cost.
UI-TARS and StableGen are model/hardware dependent and non-core.
