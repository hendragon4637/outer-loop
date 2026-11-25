# SPEC — Optional Plannotator, Doory MCP and Loupe TV integrations (v1)

**Status:** PR candidate only. Do not merge or restart production services before
the ChatGPT Bridge has validated the branch on the AI device.

## Authority, scope and protected invariants

Owner → signed project policy → Outer Loop → FIES → Git are authoritative.
Plannotator is an optional human-facing workspace; Doory is an optional
visual-artifact producer; Loupe is an optional local-only read-only TV viewer.
None may dispatch, authorize, review, promote, write FIES, or forge an agent identity.

**Do not touch** the working `OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS=1`,
Playwright MCP, Chromium native sandbox, Chromium cache/bwrap mounts, or existing
Plannotator Inbox/dispatch logic. The single intentional existing-module
change is an **opt-in** non-fsync JSONL chunk flush in `executor_vnext.py`,
with default behavior unchanged. No OpenCode, Promptfoo, extra local LLM or swap.

The three integrations are independent and disabled on installation.

## Official interfaces verified

- Plannotator Board: `plannotator card list|create|move|say|link|ship`,
  project scoped via `--project <path>`, `--json`, and a stable
  `--key` on creation. The Board switch is in Settings → Capabilities.
  An existing Plannotator project arises from an Inbox message sent from
  the associated directory. The Board may be off; no writes are then allowed.
  Projects and Agents are **existing Plannotator-native** surfaces: projects
  come from recognized directories and agents from authentic sessions. Do not
  synthesize agent sessions merely to make a dashboard look complete.
- Doory `/mcp`: Streamable HTTP; off by default. Enable
  `MCP_ENABLED=true` and `COMPOSE_PROFILES=mcp`. Create a permission-scoped
  token in Settings → AI assistants (MCP), confirm with your password. The
  user token is shown once, can be revoked, and expires no later than one year.
  `export_design` needs optional server-side export support.
- Doory Docker Compose: independent service with PostgreSQL, Django,
  realtime server, nginx web and optional MCP container. Publish only
  `127.0.0.1:18088` on the AI device. No host Docker socket is exposed
  to the Claude Executor.
- Claude Desktop: stdio MCP via `ssh -T aipc@192.168.1.14` and
  a remote wrapper that connects to the loopback Doory HTTP service with
  `mcp-remote`. A token is stored only in an AI-device owner-only file.
  The `mcp-remote` command uses an environment-expanded Authorization
  header instead of putting the token in argv or Claude Desktop JSON.

## Source files

- `outer_loop/integrations/plannotator_board_v1.py`: deterministic
  snapshot-to-Board projection, guarded apply and replay-safe per-card ledger.
- `outer_loop/integrations/doory_mcp_v1.py`: owner-only token checks,
  loopback-only URL checks, read-only MCP initialize/tool discovery.
- `deploy/doory/doory-mcp-stdio.sh`: remote SSH stdio entry point.
- `deploy/doory/claude_desktop_mcp.json`: no-secret Claude Desktop example.
- `tests/test_plannotator_doory_integrations_v1.py`: deterministic offline tests.
- `docs/BRIDGE_DEPLOY_PLANNOTATOR_DOORY_V1.md`: staged device acceptance
  and merge-then-production rollout prompt.
- `outer_loop/loupe_tv_supervisor_v1.py`: read-only SQLite job observer,
  local TV terminal/window lifecycle and exact live JSONL path mapping.
- `outer_loop/executor_vnext.py`: only the optional
  `OUTER_LOOP_LOUPE_TV_LIVE_FLUSH=1` stream-flush branch.
- `deploy/loupe/outer-loop-loupe-tv.service`: standalone user unit,
  shipped disabled, never changes the factory worker by itself.
- `tests/test_loupe_tv_supervisor_v1.py`: display, path, isolation,
  lifecycle and noninterference tests.
- `docs/LOUPE_TV_EXECUTOR_OBSERVER_V1.md`: complete verified Loupe
  architecture, display mapping, operator workflow and reviewer audit.

## Plannotator snapshot v1

Use an explicit, trusted snapshot created by Bridge from authenticated
Outer Loop/FIES, policy, git and gate evidence. Example shape:

```json
{
  "schema_version": "factory-plannotator-board.v1",
  "projects": [{
    "project_id": "PRJ-009",
    "title": "Citation integrity",
    "project_path": "/ABSOLUTE/CANONICAL/PROJECT/WORKTREE",
    "thread_id": "msg_01M85GN51V92B4TVXJR46ND8NJ",
    "status": "promoted",
    "source_kind": "git-and-gate",
    "source_receipt_sha256": "REPLACE_WITH_VERIFIED_64_HEX_SHA256",
    "source_at": "2026-11-24T10:00:00+07:00",
    "candidate_sha": "REPLACE_WITH_VERIFIED_40_HEX_SHA",
    "master_sha": "REPLACE_WITH_VERIFIED_40_HEX_SHA"
  }]
}
```

This **example is intentionally not executable** until its paths, hashes
and timestamps are replaced from evidence. Accepted statuses: queued,
authorized, running, await_external_review, await_owner, blocked, failed,
finished, promoted, merged.

Mappings:
- queued/authorized → todo
- running → in_progress
- await_external_review/await_owner/blocked/failed/finished → in_review
- promoted/merged (verified master SHA required) → done

`finished` alone is NOT `promoted`. Review status does not certify
independence. No changes to original Plannotator threads or the dispatch
poller's execute marker. A sync card links the original project thread.

## Safe operation

```bash
python3 -m outer_loop.integrations.plannotator_board_v1 plan \
  --manifest /path/to/verified-snapshot.json \
  --state /home/aipc/.local/state/outer-loop/plannotator-board.json

# Only after the plan is verified and the Board is enabled:
OUTER_LOOP_PLANNOTATOR_BOARD_SYNC=1 \
python3 -m outer_loop.integrations.plannotator_board_v1 apply \
  --manifest /path/to/verified-snapshot.json \
  --state /home/aipc/.local/state/outer-loop/plannotator-board.json \
  --allow-backfill
```

No Plannotator changes happen in `plan` mode; `apply` requires explicit
environment opt-in and command argument. The ledger is 0600 and its parent
0700. The card's create key is stable across retries. Applied receipt is
persisted after each acknowledged card. Older snapshots are not projected;
a human Board column move is preserved rather than overwritten.

A Board sync failure must not impair production task execution. Timer/
adapter is separately managed; do NOT integrate it into the worker,
autonomy daemon, Plannotator dispatch poller, FIES writer or reviewer.

**Agent panel limitation:** Authentic sessions already connected to the
Inbox populate Plannotator Agents. This PR does not fabricate agents or restart Claude sessions. Board card
state is a projection, not proof an Executor is live. The *separate Loupe
TV observer* reads an existing live JSONL stream and does not add raw
transcript streaming to Plannotator.

## Doory deployment and access

Use a pinned Doory commit/release in a separate checkout under
`/opt/aipc/services/doory` (or an operator-owned equivalent), not inside
Outer Loop. Do not execute a remote `curl | bash` installer. Review
`.env.example`, copy `.env` with mode 0600, set:

```ini
WEB_BIND=127.0.0.1
WEB_PORT=18088
SITE_URL=http://127.0.0.1:18088
DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
MCP_ENABLED=true
COMPOSE_PROFILES=mcp
# DJANGO_SECRET_KEY: generate 48+ random bytes
# POSTGRES_PASSWORD: generate independent secret
```

Then `docker compose up -d --build` or use verified, SHA-pinned upstream
images. If the repository's advertised Compose profile differs at the
pinned commit, verify upstream docs and record any adjustment.

Create admin account only through documented upstream `manage.py` workflow.
Create **separate** least-privilege Doory MCP tokens for Principal and any
future Executor usage. Don't reuse an Owner or factory control token. Keep
Principal token in:

`/home/aipc/.config/outer-loop/doory-principal.token` (owner aipc, 0600).

No token in Git, shell command line, screenshots, logs, or Claude JSON.
Install and verify a patched, version-pinned `mcp-remote` into
`/home/aipc/.local/bin/mcp-remote`; copy `deploy/doory/doory-mcp-stdio.sh`
there as `doory-mcp-stdio` (0700). This is NOT an automatic install.

Read-only readiness:

```bash
python3 -m outer_loop.integrations.doory_mcp_v1 check \
  --url http://127.0.0.1:18088/mcp
python3 -m outer_loop.integrations.doory_mcp_v1 probe \
  --url http://127.0.0.1:18088/mcp
```

The probe performs only MCP `initialize`, `notifications/initialized`
and `tools/list`; it does NOT invoke create/edit/export. Perform a
separate authorized disposable test: create a small design, edit it, export,
verify output checksum and inspect it in a browser. Use an isolated
non-production Doory workspace and remove the test design if approved.
A read-only token must not list edit tools; test a write with read-only
permissions only if the tool is exposed, expecting a rejection.

The Principal's MCP config is the checked-in JSON example. Restart Claude
Desktop to discover it. Verify `tools/list` through actual SSH stdio.

### Factory Executor access is separate

This PR intentionally does NOT add Doory to the Executor's global strict
MCP config or Bubblewrap. Doing so without a **signed, project-scoped**
capability grant would expose a write-capable service to every Executor job.
A future opt-in, policy-gated Doory tool profile can use the same
independent service. For direct **operator** Claude Code sessions on the AI
device, the stdio wrapper can be connected explicitly; this is NOT evidence
the sandboxed production Executor has access.

## Loupe TV live Executor observation

Full requirements, proven live vs archived paths, hardware-screen coordinates,
installation, flags and rollback are in
`docs/LOUPE_TV_EXECUTOR_OBSERVER_V1.md`.

The TV supervisor reads the job ledger `jobs/jobs.sqlite3` with SQLite
`mode=ro`, uses only active `executor_vnext_run` records with valid lease
and exact per-run root JSONL file, and launches up to four `xterm -e loupe
<exact_run_directory>` windows. Internal Builder/Tester/Reviewer subagent
events already contained in the Executor stream appear inside Loupe;
independent Reviewer session monitoring is outside this upgrade.

The monitor is a **separate, disabled-by-default systemd user service**.
The flush flag is an optional, explicit worker setting that can be enabled
only during a safe idle maintenance window. It does not modify existing
Claude Code CLI flags, frozen tests, authorizations or browser permissions.

The Bridge must also perform an informational, read-only check of the
independent reviewer mechanism: confirm actual launch authority and whether
Outer Loop launches `claude -p` for reviewers, or whether a separate
Principal session does so. No reviewer-monitoring implementation is required
and an unknown reviewer transcript path alone must not block merge.

## Certification gates before merge

1. CI and all relevant regression tests pass on the PR branch.
2. No changes to `executor_sandbox_v1.py`, `plannotator_dispatch_vnext.py`,
   worker/daemon, gates, FIES or policy. `executor_vnext.py` changes **only**
   an opt-in log flush while leaving all default behavior untouched.
3. Disabled-default smoke tests cause zero Plannotator/Doory/worker writes.
4. Existing Inbox threads, dispatch authorization and Playwright/Bash
   canary behavior remain unchanged.
5. Staging Plannotator Board card creation, replay and status update work
   with a verified disposable project and thread; human-move conflict
   is correctly preserved.
6. Isolated Doory service, authenticated tool listing, Principal SSH stdio
   connection, small design edit/export, backups and health pass.
7. No exposed Docker socket, secrets, unsupported MCP or unexpected LAN
   listener. Evidence checksums and rollback proof are recorded.
8. AI device has sufficient CPU, RAM and storage; zero swap remains.
9. Loupe TV monitor passes exact live path discovery, one/two-job terminal
   lifecycle, synthetic streaming/close, TV output selection, manual close,
   idle rollback, and noninterference. Test optional real Executor log flush
   using an Owner-authorized canary when available.
10. Reviewer mechanism is inspected read-only and its launch origin/path
    classified as CONFIRMED/EXTERNAL/UNVERIFIED. This *audit finding* is
    informational, not an independent-review monitoring requirement.

If any mandatory gate is blocked (e.g. no Doory user token or Board is off),
**do not merge**. Preserve evidence and state the one genuine input needed.
After success, merge the **same tested PR head** and fast-forward production
master, then rerun smoke tests and verify no active jobs were interrupted.

## Rollback

- Plannotator: stop/disable only the optional projection timer and unset
  `OUTER_LOOP_PLANNOTATOR_BOARD_SYNC`. Existing cards remain in the Board
  with their history; do not delete Inbox/Board data. No production service
  restart is necessary.
- Doory: remove the Claude Desktop connector; revoke tokens; stop the
  independent Doory Compose stack. Preserve its PostgreSQL/media volumes
  for recovery. Existing factory services are unaffected.
- Loupe TV: `systemctl --user disable --now outer-loop-loupe-tv.service`;
  remove the opt-in `OUTER_LOOP_LOUPE_TV_LIVE_FLUSH` worker setting once
  idle. No Executor/JSONL data is deleted or interrupted by the TV service.
- Factory source rollback: revert only this integration PR after an
  independently approved change if necessary. Do NOT force-reset master.
- **Never** roll back governance records, other project state, or evidence.

## References (upstream)

- https://plannotator.ai/docs/reference/inbox/
- https://github.com/backnotprop/plannotator/blob/main/packages/server/inbox-mcp-cards.ts
- https://github.com/backnotprop/plannotator/blob/main/apps/hook/server/card-command.ts
- https://github.com/shaongitbd/doory/blob/main/docs/self-hosting/mcp.md
- https://github.com/shaongitbd/doory/blob/main/docs/self-hosting/docker.md
- https://github.com/geelen/mcp-remote
- https://github.com/marktoda/loupe
