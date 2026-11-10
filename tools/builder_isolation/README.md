# LE-B-001 Builder isolation (Lane E)

Status: tooling merged, NOT deployed as a boundary. No Builder boundary is active until the owner installs the agent and a canary passes.

## Threat model
Today `ai-factory:fx-builder` runs in a cloud container as root with Read/Edit/Write/Grep/Glob/Bash. `isolation: remote` was tested and reported the same environment (not isolation). Measured with `exposure_probe.sh` (baseline: 18 secret-named env vars incl. GH_TOKEN, 83 readable other-process environ files, 9 readable transcripts, readable /root/.claude, usable GitHub token, outbound HTTPS, writable /etc, private-named benchmark files).

## Components
- `fx-builder-textonly.md`: agent with a nonexistent tool name => zero tools. Must be installed by the owner (agent registry loads at session start), then proven by a canary: harness `tool_uses` = 0 and `exposure_probe.sh` unobtainable by the agent.
- `quarantine_ingest.py`: copies an untrusted artifact into a clean dir. Rejects symlinks, hardlinks, fifos/devices, hidden/odd names, non-allowlisted extensions, binary/non-UTF-8, size/count/depth limits; read-only output copy + sha256 manifest.
- `confined_run.sh`: runs any command on a quarantined copy under bubblewrap (no network, cleared env, no home, read-only /in, writable /out only, new session) plus systemd-run limits (1500M, swap 0, 100% CPU, 400 tasks, 60 s).
- `verify_builder_isolation.py`: 21 tests (adversarial fixtures + negative access: canary secret in host env and file must not be visible). Prints no secret values.
- `exposure_probe.sh`: booleans/counts/var names only; run it inside the context under test.

## Run
`python3 -I tools/builder_isolation/verify_builder_isolation.py` (Part B needs bwrap + systemd-run).

## Limits
- Shared trust boundary: Principal and Builder are the same model family; Principal reads Builder output.
- Boundary only covers artifact handling and probe execution. Builder isolation itself needs the owner-installed zero-tool agent in a new session; until then fx-builder credentials exposure remains.
- Holdout files must live on the device (mode 700), never in the cloud container.
- Kernel/bwrap escapes are out of scope. Chrome probe needs extra binds (see tools/artifact_probe).
- Does not touch OUTER_LOOP_SANDBOX_DISABLED, #67, FIES.
