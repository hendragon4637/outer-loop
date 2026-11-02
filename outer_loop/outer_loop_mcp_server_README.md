# outer_loop remote-control MCP server

Lets you drive the outer_loop e2e lifecycle from a Claude Desktop session,
reaching this device instead of SSH'ing in by hand or using the
control-plane's own web UI. See `mcp_server.py`'s own module docstring for
the full design rationale and scope boundary -- this file is just the "how
do I actually run and reach it" steps.

## Scope, in one paragraph

Every tool here is either gated by an existing interrupt (start/resume a
draft, a run, an evaluation plan, a north-star audit) or a plain read/write
fact (list backlog, log an observation, review a finding, capture a golden
case). Nothing here launches or drives an inner-loop coding session --
`run_start` only ever cuts a worktree and lands it at `await_inner_loop`;
whatever coding harness you run against that worktree happens outside this
server entirely, same as it always has with the plain CLI. `run_resume` is
how that work's result gets submitted back once it's done (this is
"resume_run" -- an `ArtifactSubmission`, not a request for outer_loop to go
write code itself). Updating outer_loop's own code, or the control-plane
UI, is also out of scope on purpose -- that stays a separate git+SSH
deploy channel; see `mcp_server.py`'s docstring for why mixing the two
would be a mistake.

## Two ways to connect -- pick one

There are two genuinely different mechanisms for getting an MCP server
into Claude, not two configurations of the same thing:

- **Local (stdio)**: a JSON config file on the machine running Claude
  Desktop tells it to launch your server as a subprocess and talk to it
  over stdin/stdout. No network exposure, no token -- whatever launched
  the process is the access control.
- **Remote (custom connector)**: configured on claude.ai, reached over the
  network. Anthropic's own servers connect to your server, not your
  Desktop app directly -- which is why this needs a genuinely public
  `https://` URL and a bearer token, even if Desktop itself is on the
  same LAN as your outer_loop device.

**Use Option A (stdio over SSH) if you can SSH into your outer_loop
device from wherever you run Claude Desktop at all** -- same LAN, a VPN
you already have, whatever. It's simpler (one config block, no tunnel
service, no public exposure) and more secure (SSH's own key-based auth
replaces the bearer token entirely). Fall back to Option B only if SSH
access genuinely isn't available -- e.g. Claude Desktop runs somewhere
that just can't reach that device on any port at all.

## Install (both options)

```
pip install -r requirements.txt
```

(`mcp` and `uvicorn` were added there for this server -- everything else
was already required for outer_loop itself. `uvicorn` is only actually
used by Option B.)

---


> **Separate provisioning channel:** If you want Claude Desktop to install baseline OS dependencies on Ubuntu over LAN SSH, use `CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md` and the restricted `remote_admin_mcp` server. Do not use this lifecycle server as a general-purpose host installer. The provisioning account is forced to a fixed action set; this server remains the Outer Loop lifecycle/evaluation interface.

## Option A: stdio over SSH (recommended)

No server process to keep running, no token, no tunnel. Claude Desktop
launches `ssh` as a local subprocess; `ssh` relays stdin/stdout to
`python -m outer_loop.mcp_server` running on your outer_loop device, which
Desktop can't tell apart from a genuinely local process.

**Requirements**: key-based SSH access (no password prompt -- Desktop
can't answer one) from the machine running Claude Desktop to your
outer_loop device, and `outer_loop` installed there with its
dependencies.

1. On the outer_loop device, confirm `ssh <user>@<device>` works
   key-only, no prompt, from the machine you'll run Claude Desktop on.
2. In `claude_desktop_config.json` (Claude Desktop's own local-server
   config file -- Settings → Developer → Edit Config, or find it
   directly at `~/Library/Application Support/Claude/claude_desktop_config.json`
   on macOS / `%APPDATA%\Claude\claude_desktop_config.json` on Windows),
   add:

   ```json
   {
     "mcpServers": {
       "outer-loop": {
         "command": "ssh",
         "args": [
           "<user>@<outer-loop-device>",
           "OUTER_LOOP_MCP_BASE_DIR=/path/to/your/outer-loop-home OUTER_LOOP_MCP_TRANSPORT=stdio python3 -m outer_loop.mcp_server"
         ]
       }
     }
   }
   ```

   The single string in the second `args` entry is the remote command --
   SSH runs it through the remote shell, so the env vars set inline like
   that reach the process without needing a wrapper script. Use whatever
   `python3` actually resolves to on that device (a venv's full path, if
   outer_loop is installed in one).
3. Restart Claude Desktop. The 28 tools below should now be available in
   any conversation with this connector enabled -- no claude.ai step, no
   URL, no token anywhere in this path.

Same `base_dir` your CLI and control-plane already use (same
`checkpoints.db`/`backlog.db`/`northstar.db`, same `workspace/` and
`worktrees/`) -- a run or draft started from the CLI is immediately
visible here, and vice versa.

---

## Option B: public HTTPS connector (fallback, when SSH isn't reachable)

### 1. Run the server

```
export OUTER_LOOP_MCP_BASE_DIR=/path/to/your/outer-loop-home
export OUTER_LOOP_MCP_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
python3 -m outer_loop.mcp_server
```

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `OUTER_LOOP_MCP_BASE_DIR` | yes | -- | Fixed for the life of the process. Every tool call resolves paths under this one directory and refuses (`ValueError`) to resolve outside it. |
| `OUTER_LOOP_MCP_TOKEN` | yes (for this option) | -- | The bearer token every call must present. Keep it as secret as an SSH key -- with this option, it's the *only* thing gating remote control. |
| `OUTER_LOOP_MCP_TRANSPORT` | no | `http` | Leave unset/`http` for this option. |
| `OUTER_LOOP_MCP_HOST` | no | `127.0.0.1` | Bind address -- leave local; the tunnel below is what makes it reachable. |
| `OUTER_LOOP_MCP_PORT` | no | `8765` | Bind port. |

Run it under whatever process supervisor you already use for the
control-plane (systemd, supervisord, a plain `nohup`) -- it's long-running,
not a one-shot command.

### 2. Expose it as a public HTTPS URL

Anthropic's servers, not your own devices, connect to this server for a
custom connector -- so it needs a real `https://` URL they can reach, not
just something visible on your LAN or private VPN. Simplest options:

- **ngrok**: `ngrok config add-authtoken <token>` once, then
  `ngrok http 8765` -- prints a `https://....ngrok-free.app` URL. Free
  tier's URL changes on every restart; keep the process running
  continuously if that's annoying, or use a paid reserved domain.
- **Tailscale Funnel** (if you already use Tailscale): `tailscale funnel
  8765` -- prints a stable `https://<device>.<tailnet>.ts.net` URL tied to
  your device name, so it survives restarts.

Either way, don't skip this step and bind `0.0.0.0` directly -- the token
is the only thing gating access once something's publicly reachable, so
it should be the tunnel's URL that's exposed, not the raw server.

### 3. Add it to Claude on claude.ai

Connectors are configured on **claude.ai** (Settings → Connectors → **+**
→ Add custom connector), not inside the Desktop app's own settings --
once added there, it's available in Claude Desktop, Cowork, and mobile
too, since it's brokered through your account.

1. **Name**: anything (e.g. "outer-loop").
2. **URL**: `https://<your-tunnel-address>/mcp`.
3. **Advanced settings**: add a static header -- name `Authorization`,
   value `Bearer <your token>`. (This is a newer capability; if you don't
   see a header option, check you're on an account tier that has it --
   Pro/Max/Team.)
4. Save, then enable the connector for whichever conversations you want
   it in.

---

## Tool inventory (55 tools, either option)

Orientation: `list_projects`, `init_project`.

Backlog drafting (elicitation): `draft_start`, `draft_supply_north_star`,
`draft_elicit`, `draft_status`, `backlog_list`, `backlog_kanban` (every
backlog entry bucketed into todo/in_progress/done/failed, derived fresh
on every call from each run's own committed `run_meta.json` plus its
checkpoint state -- never a stored field on the backlog entry itself;
see `status.get_backlog_kanban`'s docstring), `observation_log`,
`observation_list`.

North star: `get_north_star`, `northstar_edit`, `northstar_audit_start`,
`northstar_audit_submit_plan`, `northstar_audit_status`,
`northstar_audit_list` (every audit this project has any committed
trace of, newest first -- the real "list every audit" primitive;
see `status.list_audits_for_project`'s own docstring for its one
stated gap: an audit that hasn't committed its first file yet is
invisible to it), `northstar_audit_auto_eval_plan` (unattended
counterpart to `northstar_audit_submit_plan` -- spawns opencode's
eval-plan-auto-northstar agent instead of you compiling the plan by
hand; see harness_supervisor.py).

Runs: `run_start`, `run_resume` (submit a finished run's result --
resume_run), `run_submit_evaluation_plan`, `run_status`,
`run_auto_inner_loop`/`run_auto_eval_plan` (unattended counterparts to
`run_resume`/`run_submit_evaluation_plan` -- spawn a coding-agent
harness automatically instead of you doing it by hand and pasting the
result back in), `run_drive` (chains both across as many retry cycles
as a run needs, up to `max_retries` coding attempts, until it reaches a
terminal outcome or stops and hands control back; see
`harness_supervisor.drive_run_to_outcome`'s own docstring). These four
need a real coding-agent harness (opencode today) installed and
credentialed wherever this MCP server process runs.

Review: `findings_review_run`, `findings_review_audit`,
`findings_list_reviews_run`, `findings_list_reviews_audit`.

References (new -- durable evidence for future harness runs, distinct
from a review's own `note` field): `add_reference` (attach supporting
material to a project's `.outer_loop/references/` -- `scope="project"`
by default, or a `task_spec_id` to narrow it to one backlog/task entry;
optionally linked back to the specific run/audit finding it came up
while discussing), `list_references`. Always written to the project's
workspace, so it's visible to any run/audit worktree cut afterward --
see `references.py`'s own docstring for why it can't retroactively
reach a worktree already cut before the reference was added. Same
on-disk shape (one directory per reference, `metadata.json` +
`content.txt`) the outer-loop-control-plane's own References tab
already uses, so a reference added here shows up there too, and vice
versa -- this module didn't invent a second, incompatible format.

`findings_review_run`/`findings_review_audit` also accept an optional
`reasoning_agree` (bool or omit) -- a second, independent axis from
`verdict`: did the judge's *stated reasoning* hold up, separate from
whether its pass/fail happened to match the human's. See
`state.FindingReview`'s own docstring for why this is a second field,
not folded into `verdict`.

Golden set: `golden_capture`, `golden_capture_from_review_run`,
`golden_capture_from_review_audit` (both now also accept an optional
`artifact_ref` dict -- a screenshot/clip/render/etc. pointer stored
alongside the text verdict -- and refuse with a `ValueError` wrapping
`GoldenCaptureReasoningMismatch` if the underlying review agreed on
verdict but flagged `reasoning_agree=False`; see `golden.py`), and
`golden_run` (new -- shadow-mode replay of every/selected GoldenCase on
file for a project against the real evaluator, in a disposable worktree
checked out at each case's own `source_commit`, cleaned up afterward;
nothing written into any run/audit state -- see
`golden_runner.replay_golden_set`'s own docstring. Feed its report into
`calibration_diff` as `before`/`after` to gate a policy/retrieval/prompt
change).

Evaluation policy (new -- `policy.py`): `policy_add` (build + write one
`golden_example` or `lesson` entry, project-scoped by default),
`policy_list` (every entry on file, optionally scoped to `project` or
`global`), `policy_retrieve` (the scoped lookup a real audit prompt --
or `golden_run`'s own replay -- would use: entries matching one
criterion's id and/or classification, never a full dump), `policy_promote`
(copy one project-scoped entry to global scope -- always a separate,
deliberate call, never automatic). See `policy.py`'s own module
docstring for the project (git-committed) vs. global (plain files, not
git-committed) storage split.

Calibration: `calibration_run` (real_observations logged against a run
vs. its own evaluation_findings -- agreement_score from an LLM analyst
plus kappa, a mechanical chance-corrected companion statistic; below
`min_batch_size` observations, status is `insufficient_data` and no
persona revision is proposed, but kappa is still reported when enough
structured pairs exist; writes a git-backed record and, if a revision
is proposed, appends a new persona version -- existing personas are
never edited in place), `calibration_list` (every calibration cycle
recorded for a project, newest first), `calibration_from_reviews` (a
second, deliberately separate mechanism: tallies a north-star audit's
own `scope="audit"` FindingReview records into agreement_score + kappa,
no LLM call at all, split into never-blended "auto"/"human" buckets by
the review's own `reviewer` field -- see
`calibration.run_review_calibration_for_audit`'s own docstring),
`calibration_list_reviews` (its own `calibration_list` counterpart),
`calibration_diff` (new -- diffs two `golden_run` reports, before/after
a policy/retrieval/prompt change, into a per-case `regressed`/`fixed`
accept-reject decision; `accepted` is true only when nothing regressed
and at least one case was fixed -- deliberately gated per-case, not on
the aggregate kappa alone, since an aggregate can stay flat while one
case silently regresses and an unrelated case happens to improve at the
same time; see `calibration_diff.compute_calibration_diff`'s own
docstring).
See `calibration.py` and
`calibration_graph.py`'s own docstrings for the batching-scope decision
and the kappa-pairing convention (an observation's `evidence` dict must
carry both `acceptance_criterion_id` and a boolean `criterion_verdict`
to contribute a pair -- prose-only evidence, the common case today,
contributes nothing).

`project_score` -- a project's two trust signals side by side,
retrievable any time: `audit_score` (the latest *finished* north-star
audit's pass rate, project/master-scoped) and `calibration_cycles`
(every `calibration_run` record on file, run+persona-scoped). Not fused
into one number -- they're different units of measurement; an empty
`calibration_cycles` list on a project with a good `audit_score` means
exactly "not yet corroborated by any persona review," not "trustworthy."
See `status.get_project_score`'s own docstring.

Worktree investigation (new -- not in the plain CLI, needed to actually
look at code while compiling an evaluation plan from here):
`list_worktree_files`, `read_worktree_file` (read-only, 200KB cap, can
never resolve outside its target worktree/workspace), `run_make_target`
(whitelisted to `install`/`run`/`test`/`ready`/`stop` only -- the same
five targets outer_loop itself already executes unattended; deliberately
not a general shell-exec tool -- see `mcp_server.py`'s docstring).

Sandbox: `sandbox_status` -- whether `make`/`promptfoo` calls this
device makes on outer_loop's behalf are actually running under
`systemd-run` confinement right now (`{"sandboxed": true|false}`; see
`sandbox.py`). Silently falls back to an unsandboxed call wherever
`systemd-run` isn't usable (a container without systemd, e.g.) --
useful for confirming the real AI device has it, since nothing else
would surface that fact.

## A note on `run_make_target`

This is the one execution surface this server exposes, and it's narrow on
purpose. If investigating a criterion needs more than running one of
those five Makefile targets or reading files -- a custom script, an ad
hoc grep across a huge tree, whatever -- that's still something to run by
hand on this device, same as before this server existed. Widening this
tool (a general `run_shell` with an arbitrary command) is a real,
separate decision to make deliberately, not a default to reach for -- it
would turn "can reach this server" into "can run anything on this
machine," which is a materially bigger thing to hand out than everything
else this server does put together.
