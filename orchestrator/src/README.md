# outer_loop_orchestrator

The deterministic half of the forward and audit cycles, in Go for
something meant to run continuously. Claude Desktop generates content
(north star, backlog task specs, harness choices) and hands this binary a
fixed batch; everything from there is state-machine logic against
outer_loop's own MCP tools -- zero LLM calls, exactly the split from the
design discussion.

## Harness spawning -- now entirely server-side

This went through two earlier designs before landing here; both are worth
knowing about since they explain what this binary does *not* do anymore.

**Design 1 (retired): spawn on this human device.** The harness ran on
this (human) machine, restricted to a wrapper MCP server
(`human_device_wrapper`, no longer part of this delivery) that proxied
file/exec access back to the AI device over SSH. Confinement rested on
Claude Code's own `--allowedTools`/`--mcp-config` flags -- checked against
the real docs and found genuinely underdocumented (whether naming only
the wrapper's MCP tools actually excludes Claude Code's built-in
Bash/Read/Write, or just leaves them "not pre-approved," isn't stated
anywhere; there's also no `--disallowedTools` deny-list at all). Not
something to rest a security boundary on.

**Design 2 (retired): spawn on the AI device over a second SSH
connection.** This binary itself opened a raw SSH connection to the AI
device and ran the harness there directly, hand-wrapped in a
`systemd-run` invocation mirroring `sandbox.py`'s own `_unit_args()`
recipe (`spawn.go`'s `runSpawn`/`sandboxWrap`/`checkSandboxAvailable`).
Real kernel-level confinement, same profile opencode's own install/test
path already used -- but it meant this binary carried a second,
hand-rolled way to reach the AI device (raw `ssh` + a re-implementation
of `sandbox.py`'s own flag recipe) alongside its first, proper one (the
MCP connection). That was flagged directly: *"isn't it the same as how
opencode is already spawned today? Just capable of being changed into
claude code or antigravity?"* -- and it wasn't, because opencode's own
spawn mechanism has always lived server-side, inside
`harness_supervisor.py`, reached through one MCP tool call. Design 2
never actually got claude-code onto that same footing; it built a
parallel path next to it instead.

**Design 3 (current).** `harness_supervisor.py` itself now knows how to
spawn Claude Code, not just opencode -- see
`ai_device_patches/harness_multi_backend.patch` (not applied to your live
AI device by this delivery; apply it yourself, same as
`mcp_server_sandboxing.patch`). Every `run_*_auto` function there
(`run_inner_loop_auto`, `run_eval_plan_auto`, `run_northstar_eval_plan_
auto`, `run_elicitation_auto`) takes an optional `harness` keyword
(`"opencode"` by default, unchanged), dispatched through one new
`_spawn_harness()` switch. `drive_run_to_outcome`, `run_from_backlog_
entry`, and `run_bootstrap_cycle` all take matching
`inner_loop_harness`/`eval_plan_harness`/etc. keywords now too, and those
are threaded all the way out to the MCP tool surface (`run_drive`,
`bootstrap_run_from_backlog`, `bootstrap_run_cycle`, `run_auto_inner_
loop`, `run_auto_eval_plan`, `northstar_audit_auto_eval_plan`,
`bootstrap_run_audit`, `draft_elicit_auto` -- all gained a `harness`
argument, default `"opencode"`).

The result: this orchestrator is now a **pure MCP client**. It never
opens a second connection to the AI device, never shells out to `ssh` or
`systemd-run` itself, and never constructs a harness invocation by hand.
`spawn.go` is gone entirely -- `forward.go`'s `runOneSpec` and `audit.go`'s
`runAudit` are each just "one MCP call to kick the work off (`run_drive`
or `bootstrap_run_audit`, both harness-parameterized now), one poll for
the result" -- the exact same shape the opencode-only fast path
(`bootstrap_run_from_backlog`) always used. Harness selection, sandboxing
(`sandbox.py`'s `WORKTREE_WRITE`/`GRADER_READONLY` profiles, unchanged),
and independent commit-sha derivation all happen in one place now,
`harness_supervisor.py`, for every harness alike.

**What claude-code gets its instructions from.** opencode's own agents
(`opencode/opencode.json`) each point at a prompt file under
`opencode/prompts/` -- read in full while designing this patch, and they
turned out to already be harness-agnostic prose: nothing in any of the
four (`inner_loop_auto.txt`, `eval_plan_auto_run.txt`, `eval_plan_auto_
northstar.txt`, `elicitation_auto.txt`) is opencode-specific. `_run_
claude_code()` in the patched `harness_supervisor.py` reuses that exact
same text -- prepended to the `task` argument and handed to `claude -p`
as one combined instruction -- rather than forking a second copy that
could drift out of sync. Both harnesses' agents independently read
`.outer_loop/task_spec.json` from the worktree themselves at runtime,
which is also why `TaskSpecJob.Instruction`/`AuditJob.Instruction` in
this binary are optional overrides now, not something `buildInstructionFromTaskSpec`
had to synthesize locally the way `spawn.go` used to.

**Known gap, carried forward honestly rather than papered over:**
opencode.json's own permission object is a real second layer of defense
on top of `sandbox.py` -- it explicitly denies `git push`/`git remote`/
webfetch regardless of what an agent's own prompt says. Claude Code has
no deny-list mechanism as of this writing (only `--allowedTools`, an
allow-list), so that second layer doesn't carry over to the claude-code
inner-loop-auto path: Bash has to be allowed at all for `make install`/
`make test` to work, and there's no way to grant that while still
denying just `git push`/`git remote`. `sandbox.py`'s own OS-level
confinement doesn't restrict network access either (see its module
docstring), so this isn't compensated for elsewhere yet. Mitigation,
still not implemented: a scoped SSH/OS user on the AI device, limited to
the outer-loop workspace/worktree tree, would bound what *any* spawned
process -- opencode or claude-code alike -- can reach over the network at
the OS-user level, independent of tool permissions. Tracked here, not
yet built.

**Still open: Antigravity.** `_spawn_harness()` in the patched
`harness_supervisor.py` raises a clear error for `"antigravity"` rather
than guessing -- its non-interactive/headless CLI invocation has never
been confirmed against a real installed build. Once it's installed on
the AI device and its actual headless invocation is confirmed, add an
`_run_antigravity()` alongside `_run_claude_code()` and wire it into
`_spawn_harness()`; this orchestrator needs zero changes for that, same
as it needed none to go from opencode-only to opencode+claude-code.

**Prerequisite this still can't set up for you:** Claude Code needs to
already be installed AND already logged into your subscription on the AI
device itself. That's a one-time interactive setup step on that machine,
not something this patch or this binary does.

## What's grounded vs. what's still assumed

- `run_status`/`northstar_audit_status` give an unambiguous `phase`
  (`"awaiting_harness"` / `"awaiting_evaluation_plan"` / `"finished"` /
  `"advancing"`). `run_resume`/`run_submit_evaluation_plan`'s own
  returned `"phase"` field is ambiguous (both a real retry and a
  successful advance come back `"retry"`), which is exactly why
  `drive_run_to_outcome` (inside `harness_supervisor.py`, not this
  binary) always re-checks `run_status` itself rather than trusting that
  field -- this orchestrator no longer does any phase-branching of its
  own at all for a driven run; `run_drive`'s job result is the only thing
  it looks at.
- `job_status`'s shape (`status` in `running`/`done`/`error`, plus
  `result`/`error` once settled) matches the real `mcp_server.py`'s job
  registry exactly -- confirmed by direct read, not just the smoke test.
- The MCP client's wire protocol (stdio JSON-RPC, `initialize` handshake,
  `tools/call`, both the `structuredContent` and plain-JSON-text result
  shapes, `isError`) is verified by `mcpclient_smoke_test.go` against a
  throwaway fake server (`testdata/fake_mcp_server.py`) -- `go test ./...`
  passes.
- **`MCPCommand` is grounded, not guessed.** The AI-device repo has a real
  `mcp-ssh.sh` launcher, used as the SSH remote command in the actual
  Claude Desktop `mcpServers` entry: it sources the repo's `.env`, pins
  `PATH` to the working Node/opencode build, force-sets
  `OUTER_LOOP_MCP_TRANSPORT=stdio` (the module's own default transport is
  streamable-HTTP with a bearer token -- wrong for a piped SSH process),
  then execs the venv's python. So `mcp_command` must invoke that script
  remotely, not a bare `python3 -m outer_loop.mcp_server`:
  `["ssh", "<your-host-alias>", "bash", "/opt/aipc/meta-outer-loop-system/mcp-ssh.sh"]`
  -- already set in `orchestrator_config.example.json`; only the host
  alias needs to match your own `~/.ssh/config`. This is the *only*
  connection this binary makes to the AI device now (see "Harness
  spawning" above).
- **The "opencode-inner-loop + non-opencode eval-plan" gap is closed** (and
  generalized): `run_drive` now accepts `inner_loop_harness`/
  `eval_plan_harness` independently, so any mix -- including opencode for
  one stage and claude-code for the other -- goes through the single
  `run_start` + `run_drive` path in `runOneSpec`.

One thing is still **not** verified:

**The retry bound.** `run_drive`'s `max_retries` argument is enforced by
`harness_supervisor.drive_run_to_outcome` itself (its `attempts >=
max_retries` check) -- confirmed by direct source read. Whether
`graph.py` itself bounds `await_inner_loop` independent of that is still
unconfirmed; nothing found in `nodes.py` triggers the unused
`structural_precondition_repeated_failure` escalation reason `state.py`
reserves for it. `MaxInnerLoopRetries` in this orchestrator's config is
just what gets passed through as `run_drive`'s `max_retries` -- the
actual enforcement is server-side now, not a client-side cap layered on
top the way it would have needed to be under Design 2's manual polling
loop.

**Separately, a prerequisite worth knowing about, independent of this
patch:** the actually-deployed `mcp_server.py`'s `run_make_target` runs
`install`/`test` via a plain unsandboxed `subprocess.run`, not the
`sandbox.sandboxed_run(profile=WORKTREE_WRITE)` the cloud copy uses -- the
two copies had drifted. A small patch for that is included alongside
this package (`mcp_server_sandboxing.patch`), not applied directly to
your live AI device; apply it yourself when convenient. This orchestrator
no longer calls `run_make_target` itself at all (see next section), but
`harness_supervisor.py`'s own `install`/`test` runs inside a spawned
harness's own worktree still benefit from it being sandboxed properly.

## The gate decision

Worth being explicit about a real behavior change from Design 2: under
the old hand-rolled SSH path, this orchestrator independently re-ran
`make test` itself (`remoteCheck`, via `run_make_target`) after a
claude-code inner-loop pass, and gated `run_resume`'s `gate` field on
*that* exit code rather than trusting the harness's own self-report --
deliberately more rigorous than the opencode path, which has always
trusted `report.get("inner_loop_gate_status")` (the harness's own claim
inside its final JSON block) once `commit_sha` is independently derived
via `git rev-parse`. Design 3 does not re-add that independent check for
claude-code either: `run_inner_loop_auto` treats every harness
identically now, opencode included, so claude-code's gate status is
self-reported the same way opencode's always has been. That's a
deliberate consistency trade, matching the "why complicate this, just
make it the same as opencode" direction this redesign came from -- but
it is a real loss of rigor for the harness that most needed it, worth
flagging rather than dropping silently. If independent gate verification
turns out to matter, the right fix is to add it once, inside
`run_inner_loop_auto` in `harness_supervisor.py`, for every harness
uniformly (e.g. always re-run `make test` server-side after any harness
reports `"done"`, before trusting `inner_loop_gate_status`) -- not to
bring back a client-side-only check that only covered non-opencode runs.
Not implemented in this patch; flagged for a future one.

## Config

Copy `orchestrator_config.example.json` to `orchestrator_config.json` and
fill in:

- `mcp_command` -- already set to the real launcher shape (see above);
  just swap `<your-host-alias>`/the repo path if yours differs. This is
  now the only host/connection detail this config needs at all -- no
  more `ai_device_host`/`user`/`port`/`identity`, no more
  `sandbox_user_units`, no more `spawn_timeout_seconds`/`make_target_
  timeout_seconds`: nothing in this binary reaches the AI device except
  through this one MCP connection anymore.
- `max_inner_loop_retries` -- passed straight through as `run_drive`'s
  `max_retries` (default 3).
- `poll_interval_seconds` -- between `job_status` checks (default 5).
- `log_path` -- default `./orchestrator.log`.

## Usage

Both subcommands read their payload from a file or `-` (stdin), and are
meant to be launched **detached** by whatever invokes them -- a full batch
can run for hours, well past any short-lived tool call's timeout, and
there's no reason for the caller to block on it (see the main conversation:
outer_loop's own durable state -- `backlog_kanban`, promoted commits -- is
how a caller checks progress later, not this process's own liveness). The
`nohup ... &` shape below assumes a POSIX shell (WSL counts -- build and
run this from inside your WSL distro, same as any other Linux box; it's
plain stdlib Go either way, nothing OS-specific):

```
nohup ./orchestrator forward -config orchestrator_config.json -specs batch.json \
  > /dev/null 2>&1 &
```

```json
// batch.json -- ForwardBatch
{
  "specs": [
    {
      "project_id": "habit-streak-tracker",
      "task_spec_id": "bl-004",
      "inner_loop_harness": "claude-code",
      "eval_plan_harness": "opencode"
    },
    {
      "project_id": "habit-streak-tracker",
      "task_spec_id": "bl-005",
      "inner_loop_harness": "opencode",
      "eval_plan_harness": "opencode"
    }
  ]
}
```

`instruction` is optional per spec now, for either harness -- both
opencode's and claude-code's inner-loop-auto agents read
`.outer_loop/task_spec.json` from the worktree themselves (see "Harness
spawning" above), so the default instruction already works. Only set it
if a specific spec genuinely needs different wording than the task spec
itself already gives. Specs run strictly in array order; the batch stops
at the first spec that doesn't end `"promoted"` (see `forward.go`'s own
reasoning -- later specs are assumed to build on earlier ones landing on
master).

```
nohup ./orchestrator audit -config orchestrator_config.json -job audit_job.json \
  > /dev/null 2>&1 &
```

```json
// audit_job.json -- AuditJob
{ "project_id": "habit-streak-tracker", "eval_plan_harness": "claude-code" }
```

Progress is appended as newline-delimited JSON to `log_path`
(`./orchestrator.log` by default) -- `tail -f` it, or `grep` for
`"event":"spec_error"` etc. The audit command also prints its final result
JSON to stdout on success, so Claude Desktop's next check-in can read it
directly for the human-gated review step.

## Building

Standard library only, no external Go modules -- `go build -o orchestrator .`
is enough, nothing to fetch. `go test ./...` runs the transport smoke test
(needs `python3` on PATH; skips cleanly if it's not there).
