# Outer Loop vNext — implementation and bridge integration specification

**Status: code candidate, not production-deployed or independently validated.**
Feature branch: \`feature/vnext-executor-raib-evidence\` / PR #99.
No Claude Code was launched by this PR. No RAIB originals were deleted or altered.

## 1. Goals and separation of authority

- Human owner is highest authority. Claude Desktop remains high-level Principal.
- Native headless Claude Code under Linux account \`aipc\` is an **Executor Lead**.
- Executor Lead may coordinate its own Builder, Tester, and Reviewer via prompts/subagents.
- Internal PASS is **not** independent evaluation, automatic promotion or deployment.
- Existing Outer Loop jobstore/worker, run lifecycle, FIES and RAIB remain canonical.
- Plannotator is task/review transport, not the artifact database.
- Raw executor evidence is private and **separate** from curated RAIB references.
- User/admin-controlled release remains explicit; no OpenCode or Promptfoo path is re-enabled.

## 2. Added/extended code

| File | Responsibility |
|---|---|
| \`outer_loop/executor_vnext.py\` | native \`claude -p\` session supervisor, opt-in admission, fixed worktree resolution, bounded streamed events, durable result |
| \`outer_loop/executor_evidence.py\` | per-run immutable evidence, checksums, append-only entries, Plannotator publication with read-back |
| \`outer_loop/plannotator_dispatch_vnext.py\` | explicit marked messages in registered threads; allowlisted human/agent senders, durable dedup |
| \`outer_loop/executor_publication_vnext.py\` | retry pending Plannotator outbox without rerunning Claude |
| \`outer_loop/raib_vnext.py\` | package-aware ZIP ingest, immutable source ZIP and member objects, member manifest, FTS5 and human review records |
| \`outer_loop/raib_preprocess_vnext.py\` | image/video/3D preview operators, derivative lineage and optional durable preprocess jobs |
| \`tools/raib_blender_preview_vnext.py\` | authentic native preview of supported 3D models |
| \`outer_loop/jobstore.py\`, \`job_worker.py\` | explicit named allowed targets; retired OpenCode jobs still rejected |
| \`outer_loop/mcp_server.py\` | opt-in executor enqueue/status and read/submit RAIB package operations |
| \`outer_loop/vnext_contracts/*.json\` | versioned examples/validation contracts |
| \`tests/test_vnext_executor_raib.py\` | local synthetic regression tests |
| \`deploy/systemd/outer-loop-executor-*.service/timer\` | disabled-by-default user-service templates |
| \`.gitignore\` | exclude actual runtime data, caches, generated previews, and SQLite DBs |

## 3. Run as aipc — mandatory runtime configuration

On the Ubuntu AI device, the runtime account is **aipc**, not root.
Home \`/home/aipc\`; repository \`/opt/aipc/meta-outer-loop-system\`;
state \`/opt/aipc/meta-outer-loop-system/outer-loop-home\`.
Use the existing project \`uv\` environment; do not install into system Python.

Before enabling features:

1. Confirm the deployed Git commit, clean production worktree, service unit names, free disk/RAM, \`swapoff\`, and CAS backup.
2. Check \`id -un\` is \`aipc\` inside every supervisor/service/CLI context.
3. Verify Claude Code CLI \`claude --version\` and \`claude --help\`; confirm actual headless authentication, subscription/provider eligibility, and flags in the installed version.
4. Check that Plannotator Inbox CLI supports \`send_message\` attachments, \`read_thread\` with full format, and stable idempotency keys.
5. Confirm relevant optional tools: Blender, Godot, FFmpeg, Pillow, Playwright, computer-use-linux, uv.
6. Run focused and full factory regressions in an isolated branch/worktree **before** merging/deploying.
7. Preserve \`OUTER_LOOP_SANDBOX_DISABLED\` and existing runtime guardrail state; do not turn retired paths back on.

## 4. Executor workflow

Existing factory project workspace: \`<state>/workspace/<project_id>\`,
or named run worktree \`<state>/worktrees/<project_id>/run-N\`.
No arbitrary absolute workspace path is accepted from Plannotator.

Enable only after validation in the **existing worker service environment**:

\`\`\`sh
OUTER_LOOP_ENABLE_EXECUTOR_VNEXT=1
OUTER_LOOP_EXECUTOR_USER=aipc
OUTER_LOOP_CLAUDE_BIN=claude
OUTER_LOOP_EXECUTOR_PERMISSION=acceptEdits
OUTER_LOOP_BASE_DIR=/opt/aipc/meta-outer-loop-system/outer-loop-home
\`\`\`

Preflight:

\`\`\`sh
.venv/bin/python -m outer_loop.executor_vnext preflight
\`\`\`

Owner/Principal explicit task can use factory MCP \`executor_vnext_enqueue\` or CLI:

\`\`\`sh
.venv/bin/python -m outer_loop.executor_vnext enqueue \
  --project-id DEMO_PROJECT --run-id canary-001 --target workspace \
  --thread-id EXISTING_THREAD_ID --task "Make a tiny change and run the tests"
\`\`\`

For automatic Plannotator dispatch, populate the JSON template with a **real registered
thread** and project ID. The accepted message format is:

\`\`\`text
~~~outer-loop-exec-v1
{"kind":"execute","run_id":"canary-002","task":"Fix the existing test failure and show GUI evidence"}
~~~
\`\`\`

Only messages in configured threads from permitted authors are considered.
Plain chat, evidence replies and messages without this marker are not tasks.
The oneshot dispatcher uses \`plannotator inbox call ... read_thread\`; configure
its user-systemd timer after validation. Repeat delivery is deduplicated.

When an executor completes, the worker records verified source evidence and asks
the publisher to send attachments into the same Plannotator thread. A publication
record is \`MESSAGE_READ_BACK\` when the message ID was located again, **not**
\`GUI_VERIFIED\`. The Bridge must independently open images/videos in the real UI.
If publishing fails the receipt remains \`PUBLISH_PENDING\` and the outbox timer
retries; it does not restart the agent just to retry a message.

No automatic model-level performance or quality proof is claimed from an exit code
alone. \`SELF_EVALUATED_PASS\` means the agent claimed success with an exit-zero
result; repeatable tests and human/independent inspection are separate.

## 5. RAIB data pipeline and storage upgrade

Existing authoritative bank:
\`<state>/reference_bank/catalog.sqlite3\` and \`objects/sha256/<prefix>/<digest>\`.
**Do not replace the catalog** or edit the 130 reported objects. Migration adds
new tables \`package_vnext\`, \`package_member_vnext\`, \`derivative_vnext\`,
\`package_quality_history_vnext\`, \`package_retrieval_vnext\` and
\`package_fts_vnext\`, leaving v3 tables intact.

This version implements owner-vetted ZIP imports, not unattended source crawling
for all nine original sources. Discovery adapters remain a separate workstream.

Source ZIP original + member objects are immutable CAS bytes. A logical package
has a pinned source URL/revision, declared rights, members and hashes.
New packages and derivatives begin \`PENDING\`.

Current separate limits:

- Legacy ReferenceBank individual original: 64 MiB (**unchanged**).
- Legacy collector archive: 100 MiB (**unchanged**).
- vNext owner-vetted ZIP: 256 MiB compressed, 512 MiB expanded, 10,000 files,
  256 MiB per member, bounded compression ratio.
- Different limits are **different explicit ingestion paths**, not automatic bypasses.

Example:

\`\`\`sh
.venv/bin/python -m outer_loop.raib_vnext \
  --root /opt/aipc/meta-outer-loop-system/outer-loop-home/reference_bank \
  ingest-zip --archive /home/aipc/downloads/verified-animals.zip \
  --title "Owner supplied verified animal pack" \
  --source-url owner-upload:quaternius \
  --source-revision VERIFIED_SOURCE_REVISION \
  --license CC0-1.0 --rights-confirmed

.venv/bin/python -m outer_loop.raib_vnext search "wolf"
.venv/bin/python -m outer_loop.raib_vnext verify PACKAGE_ID
.venv/bin/python -m outer_loop.raib_vnext materialize PACKAGE_ID TASK_ID
.venv/bin/python -m outer_loop.raib_preprocess_vnext --package-id PACKAGE_ID
\`\`\`

Image preview runs with Pillow; native FFmpeg/Blender preview requires an explicit
\`--enable-native\` flag and installed tools. No asset receives approved quality
merely because a preview was generated. Authenticated/human-reviewed approval is
recorded through an explicit \`review\` command with the pinned manifest hash.
CLI-supplied reviewer identity is a **human attestation**, not proof of independent
review; do not convert it to \`professional_exemplar\` without independent audit.

## 6. Disk and Git policy

All runtime bytes belong under \`outer-loop-home\`, never the Git repository's
tracked source folders. \`.gitignore\` excludes generated datasets, evidence,
SQLite DBs and staged artifacts. Git tracks **only** code, schemas, templates,
tests and small synthetic fixtures. Do not \`git add -f\` operational files.
Check with \`git status --short\` and \`git check-ignore -v\`.

RAIB and Executor Evidence Store remain separate. Cross-store references are
typed IDs/hashes, not ambiguous copied filesystem paths.

## 7. Required bridge verification before merge/deploy

\`\`\`sh
cd /opt/aipc/meta-outer-loop-system
.venv/bin/python -m pytest -q tests/test_vnext_executor_raib.py
.venv/bin/python -m ruff check \
  outer_loop/executor_vnext.py outer_loop/executor_evidence.py \
  outer_loop/plannotator_dispatch_vnext.py outer_loop/executor_publication_vnext.py \
  outer_loop/raib_vnext.py outer_loop/raib_preprocess_vnext.py \
  tools/raib_blender_preview_vnext.py tests/test_vnext_executor_raib.py
.venv/bin/python -m pytest -q
\`\`\`

Then a **real headless Claude canary**, Plannotator thread read-back and
human-visible previews, duplicate dispatch/replay, worker restart and publication
outbox retry. Record actual failures and repair via new PR, not hidden edits.

RAIB canary: create a small CC0 test ZIP with model+texture files, ingest, verify,
re-ingest, materialize, generate real source preview; confirm hashes and v3 legacy
record counts unchanged. Separately test oversized/malicious archives.

## 8. Known limitations to address after canary

- No guarantee that Claude subagents actually ran: only their reported trace can
  be analyzed; strict Builder/Tester/Reviewer role enforcement is a follow-up.
- Execution can be continued with a known session ID, but the worker does not
  automatically relaunch a failed headless run after a device reboot; it must
  reconcile process state and be given an explicit resume.
- Source adapters for all nine RAIB sites and an end-to-end automatic augmentation
  approval workflow are not implemented by this one PR.
- FTS5 currently indexes new logical vNext packages, not every historical v3 row.
  Original \`reference_search\` continues serving historical records.
- Artifact-level mixed-license manifests require an extension: a package-wide
  declared license is insufficient to promote mixed-license material.
- GUI attachment rendering and actual subagent quality need independent checks.
- RAIB source acceptance is separate from independently approved exemplar status.
- REA/FIES promotion remains governed by existing independent acceptance paths.

These limitations are explicit release blockers for the **full** seven-workpackage
roadmap; they are not blockers for a bounded canary of the features delivered here.

## 9. Rollback

1. Disable \`OUTER_LOOP_ENABLE_EXECUTOR_VNEXT\` and \`OUTER_LOOP_ENABLE_RAIB_VNEXT\`.
2. Disable the two new user timers.
3. Preserve all evidence, source ZIPs, CAS objects, Plannotator receipts, SQLite ledgers.
4. Revert code via Git only after recording the tested deployed revision.
5. Leave additive RAIB vNext tables/data in place; never overwrite a newer catalog
   with an older backup containing fewer references.
6. Verify original CAS hashes and catalog integrity, worker and existing services.
