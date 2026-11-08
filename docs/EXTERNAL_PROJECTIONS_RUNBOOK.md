# Gotify and Plane projections

These adapters mirror a small allowlist of immutable FIES events. They are
delivery-only: Plane and Gotify never approve, evaluate, promote, or mutate
FIES. The SQLite outbox at `outer-loop-home/integrations/projections.sqlite3`
provides at-least-once retries and stable deduplication.

Secrets are owner-only files outside Git. Set `FACTORY_GOTIFY_TOKEN_FILE`.
Plane additionally requires `FACTORY_PLANE_TOKEN_FILE`,
`FACTORY_PLANE_WORKSPACE`, and `FACTORY_PLANE_PROJECT_ID`. Generate the
Plane PAT in Profile Settings; never manufacture it from the database.

Disable safely with:
`systemctl --user disable --now outer-loop-projections.timer`.
Factory writes continue while either service is down; pending rows retry with
bounded exponential backoff. Back up the projection SQLite file with SQLite's
online backup API and Gotify's `data` directory while the container is stopped
or via a consistent SQLite backup. Plane remains authoritative only for its
human comments and assignments; Git/FIES remain authoritative for factory facts.
