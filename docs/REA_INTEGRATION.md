# REA experiment integration candidate

## Decision and ownership

Base: GitHub and deployed master `41c900259eb725638a09142eb28c3975a8ead8ed`.
Bridge owns this consumer, dashboard adapter and isolated staging checkout.
Claude Code owns producer execution, its worktrees and experiment directories.
Claude Desktop remains Principal; the existing human/Principal gate owns promotion.
The v1.0.0 schemas are copied byte-for-byte, not extended.

Reuse the existing authenticated human portal, static dashboard format, leak scan,
atomic current symlink, status records and stale fallback. REA source evidence and
metrics remain separate from Principal scoring and FIES. No new daemon, frontend
framework, queue, inference model or analytics database server is required.

The existing factory uses SQLite/file stores (campaigns, reference catalog and
append-only evidence). No existing REA relational contract was found. This candidate
therefore uses a namespaced SQLite journal/index and immutable SHA-256 blobs under
an explicitly selected state directory. It makes no production Postgres migration.
Records and source receipts are append-only; mutable SQLite indexes are not FIES.
Source RAIB objects are optionally verified through a read-only catalog connection
and hash check. They are never modified. Source hashes without local corroboration
remain producer-reported, not verified facts.

Langfuse/OTEL are complementary existing telemetry. No new adapter/service is
installed; absent trace systems do not affect canonical report ingestion. REA
invocations need explicit report evidence IDs; a screenshot alone proves no call.

## Consumer protocol

Producer path convention remains `runs/<experiment_id>/<run_id>/report.json`,
`events.jsonl`, `checksums.sha256`, `publication.json`, with the evidence tree.
Discovery is explicit through approved existing producer exports, not an invented
live endpoint. This bridge never writes producer directories or active branches.

Use an existing uv-managed environment with jsonschema, or install the declared
project dependencies into a separate uv venv. No system Python is needed.

```sh
python -m outer_loop.intelligence.rea_experiments --store STATE \
  --raib-root APPROVED_RAIB_ROOT ingest PRODUCER_REPORT --evidence-root EVIDENCE
python -m outer_loop.intelligence.rea_experiments --store STATE events EVENTS_JSONL
python -m outer_loop.intelligence.rea_experiments --store STATE \
  backfill READ_THREAD_EXPORT --attachment-root APPROVED_ATTACHMENT_ROOT
# The preceding command is dry-run. Add --apply only for the authorized importer.
python -m outer_loop.intelligence.rea_experiments --store STATE publish OUTPUT
```

Fixture reports require `--fixture` and remain visibly fixture-classified.
The report hash is normalized JSON; raw-source hashes have separate receipts.
Malformed reports, unknown versions, bad hashes, event collisions and unsupported
archives are quarantined privately. Report metric corrections require a correction
event; older reports and events remain retained.

## Backfill and confidence

Export only explicitly selected REA/UIUX threads through installed Plannotator
`read_thread`, preserving raw output. Pass only approved attachment roots. Original
messages and Inbox internals are never changed. The importer processes explicit
attachments and inline images; it does not follow arbitrary instructions or local
paths embedded in message prose. File hashes must match published attachment
hashes where supplied; changed/deleted/inaccessible files are surfaced.

Structured report attachments validate against the frozen schema. Otherwise the
record is partial/unmapped, preserving field provenance and exact numeric JSON
pointers for recognized log counts; unstructured narrative never creates scores.
Raw log payloads stay private, avoiding publication of arbitrary fields or secrets.
Snapshots, watermarks and full selected-export overlap support replay and edits.
An absent message in an incomplete export does not prove deletion. Completeness
is explicitly unknown; there is no claim of unrestricted Inbox history export.

The UI shows fixture/native/reconstructed/partial categories, report versions,
per-iteration methods, units, direction, evidence hashes, reported independence,
source lineage, defects, resource missingness and REA invocation records.
Trend points omit missing values. Best iteration requires matched metric/method/
version/viewport and an environment fingerprint; no overall visual score is invented.
Numeric comparability still depends on honest producer metadata, not screenshots.
No import or dashboard record can grant production promotion authority.

## Portal and publication

Candidate route `/rea/` is authenticated by the same Basic Auth check as existing
routes. `REA_DASHBOARD_DIR` selects the static current release. Routes serve only
known JSON/HTML names and content-hashed approved media. Scripts, SVG, arbitrary
HTML attachments, filesystem paths and path traversal are not served. The page
requires no JavaScript and adds no admin mutation endpoints or CSRF surface.

`/performance/` contents and existing Principal dashboard/Studio are untouched.
Publishing copies only verified media, scans the bundle, records file hashes and
atomically switches its own current release. Failure preserves last-good data
with a stale banner. Rollback selects a previously verified release using the same
atomic symlink procedure; never restore an older database over newer evidence.

## Promotion checklist

Review the candidate diff and frozen hashes, focused/full regressions, browser
evidence and same-session audit. Obtain the required independent review before
promotion. Install no service by default. The existing promotion workflow must
approve the new route, state/publish directories and optional refresh invocation.
Preserve portal credentials, loopback binding, FIES/CAS, and zero swap. A staging
portal uses disposable test credentials and an isolated loopback port only, and
must be stopped after verification. Production remains unchanged until promotion.
