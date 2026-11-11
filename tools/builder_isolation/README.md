# LE-B-001 Builder isolation (Lane E)

Status: tooling merged, NOT deployed as a boundary. No Builder boundary is active until the owner installs the agent and a canary passes.

## Threat model
Today `ai-factory:fx-builder` runs in a cloud container as root with Read/Edit/Write/Grep/Glob/Bash. `isolation: remote` was tested and reported the same environment (not isolation). Measured with `exposure_probe.sh` (baseline: 18 secret-named env vars incl. GH_TOKEN, 83 readable other-process environ files, 9 readable transcripts, readable /root/.claude, usable GitHub token, outbound HTTPS, writable /etc, private-named benchmark files).

## Components
- `quarantine_ingest.py`: copies an untrusted artifact into a clean dir. Rejects symlinks, hardlinks, fifos/devices, hidden/odd names, non-allowlisted extensions, binary/non-UTF-8, size/count/depth limits; read-only output copy + sha256 manifest.
- `confined_run.sh`: runs any command on a quarantined copy under bubblewrap (no network, cleared env, no home, read-only /in, writable /out only, new session) plus systemd-run limits (1500M, swap 0, 100% CPU, 400 tasks, 60 s).
- `verify_builder_isolation.py`: 21 tests (adversarial fixtures + negative access: canary secret in host env and file must not be visible). Prints no secret values.
- `exposure_probe.sh`: booleans/counts/var names only; run it inside the context under test.

## Run
`python3 -I tools/builder_isolation/verify_builder_isolation.py` (Part B needs bwrap + systemd-run).

## Limits
- Shared trust boundary: Principal and Builder are the same model family; Principal reads Builder output.
- Boundary only covers artifact handling and probe execution. Builder isolation itself is not provided here (zero-tool agent idea withdrawn); until then fx-builder credentials exposure remains.
- Holdout files must live on the device (mode 700), never in the cloud container.
- Kernel/bwrap escapes are out of scope. Chrome probe needs extra binds (see tools/artifact_probe).
- Does not touch OUTER_LOOP_SANDBOX_DISABLED, #67, FIES.

## Existing fx-builder (unchanged) - measured 2026-11-10
Canary with synthetic sentinel, existing `ai-factory:fx-builder`, user-settings deny rules set live:
- Read/Grep/Glob on denied dir, and Read via symlink: DENIED (harness-enforced, applied live).
- Bash `test -r` on same path: SUCCEEDED (deny rules do not bind Bash; classifier blocks are non-deterministic and not a boundary).
- Secret-named env vars still present in Bash (3/3 probed); CLAUDE_CODE_SUBPROCESS_ENV_SCRUB set via settings did not scrub live.
- sandbox.enabled/credentials.* in user settings: not applied live (no bwrap before; bwrap installed after, still not applied).
- Write inside workspace: SUCCEEDED (capability preserved).
- Plugin subagents cannot carry hooks/mcpServers/permissionMode; settings are per session, not per subagent.
Conclusion: no enforceable Builder-only boundary in the current session. `cloud_settings.hardened.candidate.json` must be tested in a fresh session (Principal is bound by it too).

## AQ-005 prototype: restricted Builder exec interface (`builder_exec.py`)
Status: prototype, NOT deployed, NOT registered in any MCP config, NOT a Builder boundary.
A stdio MCP server meant to run on the AI device with tools `builder_write`, `builder_read`, `builder_list`, `builder_exec` over one workspace directory. File tools refuse symlinks (checked per path component, no-follow open), hidden names, unsafe/oversized/binary/non-UTF-8 content and unlisted extensions; `builder_exec` reuses the confined-runner recipe (no network, cleared env, no home, only the workspace writable at `/work`, memory/CPU/tasks limits, 60 s). Tests: `AQ005_REQUIRE_CONFINEMENT=1 python3 -I tools/builder_isolation/verify_builder_exec.py` (28; Part B needs bwrap + `systemd-run --user`; without the env var it is skipped when unavailable). Internal security review (read-only subagent, not independent) found no escape; its 2 high resource-exhaustion findings are fixed and tested.
It becomes a boundary only if ALL hold, none of which this PR provides: (1) a Builder agent definition whose only tools are these four (no native Read/Write/Edit/Glob/Grep/Bash); (2) the server registered by the owner in the MCP config so that only that agent reaches it (the runtime does not support per-subagent MCP scoping for plugin agents: see the exposure notes above, so the Principal session would also see these tools); (3) a canary showing the Builder cannot reach Principal env/transcripts/credentials. Removing native tools changes Builder capabilities (no multimodal image read of local files) and needs the owner to approve the agent change. Symlinks created inside the sandbox are refused by the file tools; artifacts must still go through `quarantine_ingest.py` before any host-side use.

### Update: MCP client compatibility and screenshots (this branch)
- Validated against the real MCP Python SDK client (v2.3.0, stdio): initialize (protocol version negotiated), tools/list, tools/call, ping. The test (`test_real_mcp_sdk_client`) is skipped unless `mcp` is installed; run it with `python -m venv v && v/bin/pip install mcp && v/bin/python -I tools/builder_isolation/verify_builder_exec.py`.
- New tool `builder_view_image`: returns a PNG/JPEG/GIF/WEBP (<= 2 MB, magic-byte checked, no symlinks) from the workspace as an MCP `image` content block so a Builder confined to `builder_*` tools can still interpret screenshots. Screenshots are placed in the workspace by the Principal (or produced inside the sandbox). What is NOT verified: that the Claude client forwards MCP image blocks to a plugin subagent's model, and that a plugin subagent whose `tools` list names only `mcp__<server>__builder_*` tools can call them. Both need an owner-registered server and a plugin update; until a canary shows it, multimodal preservation is UNPROVEN.
