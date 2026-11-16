# Existing versus RAIB Phase 1

| Concern | Existing factory | RAIB Phase 1 staging choice |
|---|---|---|
| Durable evidence | FIES SQLite/WAL, immutable dataset snapshots | Reuse FIES event references; keep RAIB catalog separate and reversible in staging |
| Artifact contracts | `artifact_publication.py`, capability lineage | Stable RAIB IDs/hashes link to those contracts; canonical source bytes remain separate |
| Search | Chroma/Neo4j services exist | Phase 1 uses deterministic SQLite keyword/facet search; no new vector database |
| Object storage | MinIO and artifact paths exist | Staging uses local SHA-256 objects to avoid production bucket/schema changes; production adapter remains approval-gated |
| Principal interface | Authenticated Outer Loop MCP | Add read tools and one builder-only materialization tool to the same server |
| Worker | Durable fenced job worker and Bubblewrap isolation | Return a read-only TTL materialization path; task execution remains the existing worker's responsibility |
| Review | Plannotator Inbox | Attach actual previews and immutable REP manifest; review stays PENDING |
| Visual QA | No universal visual corpus browser | Optional isolated FiftyOne view, rebuildable from RAIB manifests; not canonical |
| Learning | Lessons Learned and Gold promotion gates | Phase 1 records links only; extraction and promotion remain NOT_RUN |
