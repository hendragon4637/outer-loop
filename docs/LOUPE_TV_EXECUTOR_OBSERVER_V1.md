# Loupe TV Live Observation — Executor-only additive v1

## Verified upstream and production behavior

- Upstream Loupe: https://github.com/marktoda/loupe. Installed locally
  by Owner at `/opt/aipc/loupe`. Keep that installation unchanged.
- Loupe launches as `loupe /EXACT/DIRECTORY`, not a JSONL filename.
  Its watcher reads direct `*.jsonl` children only; it does not recursively
  search the project/run tree. Verified against Loupe `src/main.rs` and README.
- Factory's real Executor stream is written while running to:
  `$OUTER_LOOP_BASE_DIR/executor-evidence/<project_id>/<run_id>/claude-events.jsonl`.
  **Only after completion** does `EvidenceRun.record_file(...,
  "raw/claude-events.jsonl")` archive a copy. Do not use the `raw`
  directory for a live session.
- The canonical job table `jobs/jobs.sqlite3` has `tool`,
  `status=running`, `args_json` containing project/run ids, and worker
  lease timestamps. Other tools/job types are deliberately ignored.
- Loupe shows Builder, Tester and Internal Reviewer **subagent events if
  present in the Executor JSONL**. There is no new separate window per
  nested role. The separate independent reviewer is out of scope for v1.

## Purpose

When an authorized native `executor_vnext_run` job starts writing stream
JSONL, show it in its own Loupe terminal on the HDMI/TV connected to the AI
device. Support 1–4 concurrent live runs. Automatically close only the
Loupe/xterm process group after the job exits, after a bounded grace period.

## Architecture and noninterference

```
Existing worker claude -p -> EvidenceRun/claude-events.jsonl (0600)
                                 |
                         read-only observation
                                 |
jobs/jobs.sqlite3 (SQLite mode=ro) -> independent systemd --user observer
                                            |
                                  xterm -e loupe <run_dir>
                                            |
                                  TV graphical display only
```

A standalone, initially disabled `outer-loop-loupe-tv.service` reads the
job table as SQLite mode=ro. It **never** writes a job, FIES, or factory
state, never launches/stops Claude, and never modifies Plannotator,
Doory, credentials, worktrees, existing MCP configuration, Bash flags,
Playwright or Chromium. The viewer receives only `HOME`, `USER`,
`DISPLAY`, `PATH`, `TERM`, `LANG` and optional `XAUTHORITY`, not
factory/Claude credentials.

File location is derived from **validated IDs in canonical running
job records**, never a recursive glob of private folders. The viewer
starts only after the exact live JSONL exists, has data, belongs to the
current user and is not a symlink. Stale leases, arbitrary job types,
missing, empty and symlink logs are ignored.

An Owner manually closing a Loupe window suppresses automatic reopening
for that same job until it finishes; no infinite reopen loop.

Windows close when the ledger no longer reports a live running job plus
`--close-after-seconds` (default 12). Closing a viewer never signals
the Claude process. A monitor restart automatically reconstructs
running windows from the canonical ledger; all children it created are
terminated on service shutdown. Monitoring may miss a short run when
the service is down; this has no execution effect.

## Flush compatibility

Existing `executor_vnext._run_claude` uses buffered stream writes. This
PR adds a **one-conditional**, zero-default-impact change:

```text
OUTER_LOOP_LOUPE_TV_LIVE_FLUSH=1
```

When enabled in the **Executor worker's environment**, Python calls
`log.flush()` after each received chunk. It does **not** call `fsync()`
per chunk, change stream contents, insert events, alter retries, or
change exit semantics. Without the flag, existing stream buffering
remains unchanged; Loupe can lag until buffer drains. Do NOT add
`--include-partial-messages` or change Claude flags merely for the TV
view. That optimization is independent and needs a separate benchmark.

## TV display and installation

Never use the existing computer-use-linux Xvfb `:98`/`:99`; TV uses
the logged-in graphical session's actual X11/XWayland `DISPLAY`.
Run `xrandr --query` in that session and find the connected HDMI/DP
monitor geometry (`WIDTHxHEIGHT+X+Y`). For XWayland or multi-seat, verify
actual screen placement visually; xterm's geometry may be compositor-
controlled. Do not blindly assume `:0` or that `DISPLAY=:0` selects
the physical TV in a multi-monitor desktop.

Install `xterm` if not present using the normal trusted Ubuntu package
manager. Resolve the actual installed Loupe executable with
`command -v loupe` or `/opt/aipc/loupe/target/release/loupe` and
verify its version/source. Do not reinstall/replace Loupe without reason.

Install `deploy/loupe/outer-loop-loupe-tv.service` to
`~/.config/systemd/user/`. It is **not auto-enabled** by the PR.
The service uses `EnvironmentFile=%h/.config/outer-loop/loupe-tv.env`;
create it as owner-only 0600 with actual display information:

```dotenv
DISPLAY=:0
# XAUTHORITY=/actual/desktop/Xauthority (if required)
OUTER_LOOP_LOUPE_TV_X=1920
OUTER_LOOP_LOUPE_TV_Y=0
OUTER_LOOP_LOUPE_TV_WIDTH=1920
OUTER_LOOP_LOUPE_TV_HEIGHT=1080
```

**These are examples, NOT detected TV coordinates**. A single TV
primary display may instead have origin `0,0`.

If the installed Loupe executable isn't in `~/.cargo/bin/loupe`, use
a **systemd drop-in** to replace only the `ExecStart` arguments, or a
trusted symlink within `~/.cargo/bin` to the installed pinned executable.
Do not modify `/opt/aipc/loupe` or use `npx`.

Commands (from the matching staging/production git checkout):

```bash
python3 -m outer_loop.loupe_tv_supervisor_v1 --base-dir /opt/aipc/meta-outer-loop-system/outer-loop-home --once
systemctl --user daemon-reload
systemctl --user enable --now outer-loop-loupe-tv.service
systemctl --user status outer-loop-loupe-tv.service
journalctl --user -u outer-loop-loupe-tv.service -n 50 --no-pager
```

The `--once` command never launches terminals and requires no active
Claude session. **Do not activate the service for an empty/missing TV
desktop**. During staging, use a disposable isolated SQLite job ledger
and a synthetic JSONL writer to demonstrate TV spawn/live updates/close
without consuming Claude quota. Then certify against a new,
Owner-authorized real canary when available.

For prompt/block roles, Loupe may show sensitive task or tool output;
only display it on an Owner-trusted TV, and do not stream it over the LAN
or upload screenshots containing credentials.

## Acceptance, regression, rollback

1. `python3 -m pytest -q tests/test_loupe_tv_supervisor_v1.py`
   and existing Executor/Browser/Bash/jobstore regression suites PASS.
2. Observe a synthetic or authorized live run appearing **on the TV**,
   not the existing Xvfb; make it stream twice and verify updates.
3. With two parallel fake jobs, verify independent windows and bounded
   resources. Verify queued/finished/expired-lease jobs do not spawn.
4. Terminate one job normally; verify only its Loupe window closes after
   grace, with the other job and factory unaffected.
5. Close one viewer manually; verify no immediate reopening.
6. Disable/restart the observer; verified Claude execution remains
   uninterrupted and old Inbox/Playwright/Doory functions continue.
7. With `OUTER_LOOP_LOUPE_TV_LIVE_FLUSH=1` on an idle worker, run one
   authorized real canary. Record whether updates arrive promptly.
   Inspect no regression in Claude permissions, browser or artifacts.
8. After success, stop and disable this **single user service**:
   `systemctl --user disable --now outer-loop-loupe-tv.service`.
   Remove `OUTER_LOOP_LOUPE_TV_LIVE_FLUSH` from the worker (restart
   only when idle); leave all JSONL, jobs, FIES, approvals and code intact.

## Separate reviewer mechanism **check only** (nonblocking)

Do not build reviewer monitoring or change protected-tier gates in this PR.
The Bridge must check/read-only:
- `autonomy_controller_v1` `await_external_review` transition,
  `mcp_roles` authenticated reviewer identity/separation, and
  `frozen_review` exact-SHA/signature validation;
- live deployment's actual reviewer launch authority, command or session,
  and any transcript path if a real session/evidence exists;
- evidence whether the reviewer is truly started by factory `claude -p`,
  by Claude Desktop Principal, or another external session.

Report `AUTO_LAUNCHED_CONFIRMED`, `EXTERNAL_CONFIRMED` or
`NOT_VERIFIED`, with evidence. **Reviewer-monitoring support is
explicitly not required to merge this Executor-only observer**.
A review cannot be asserted independent solely from Loupe output.

## Proof and sources

- Loupe upstream README and `src/main.rs`
- `outer_loop/executor_vnext.py` `execute_job` and `_run_claude`
- `outer_loop/executor_evidence.py` `EvidenceRun.record_file`
- `outer_loop/jobstore.py` read-only ledger schema
- `outer_loop/mcp_roles.py`, `outer_loop/frozen_review.py`,
  `outer_loop/autonomy_controller_v1.py`.
