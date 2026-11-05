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

Every adapter execution fails closed unless both a user systemd manager and
Bubblewrap are available. The production call path creates a transient user unit
with `MemoryMax`, `MemorySwapMax=0`, `CPUQuota`, `TasksMax`,
`NoNewPrivileges`, and `RuntimeMaxSec`; inside it, Bubblewrap provides a
read-only project mount, an empty temporary root, separate user/PID/IPC/UTS/
cgroup namespaces, no network namespace access, and a minimal environment.
There is no unsandboxed fallback. These controls were verified with live memory
exhaustion, timeout, host-sentinel, write, network, and credential tests; merely
inspecting the command string is not accepted as evidence.

The four MCP tools were verified with a simulated MCP SDK client using separate
test-only builder and reviewer tokens. Actual Claude Desktop client compatibility
remains unverified until that client is available; no simulation is represented
as Claude Desktop evidence.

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
