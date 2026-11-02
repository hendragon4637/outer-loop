# HOPT probe runner and coding task set (v0.1)

Six tiny bug-fix tasks (3 `probe`, 3 `heldout`) and an isolated runner. This is the "separately approved isolated
runner" that `HARNESS_OPTIMIZATION_PILOT_v20.7.md` says was missing. It executes agents; the ledger
(`harness_optimization.py`) still executes nothing.

**Validated, not yet measured.** Grader checks (run in CI-less sandbox and on the device):
oracle (reference fix) passes 3/3 on both splits; null agent passes 0/3. A partial fix fails the hidden tests.
No real agent has been run, so no harness comparison exists yet. A real run needs a working model key
(the device's OpenCode key expired on 2026-10-26) and a human decision on the runner.

```
python run_probe.py --split probe --oracle
python run_probe.py --split heldout --agent "<command reading $TASK_FILE>" --harness harness.json
```

Per task: fresh temp dir, scrubbed env (PATH, LANG only; no tokens, HOME=temp), network cut with `unshare -rn`
when available, timeout, then hidden tests are copied in AFTER the agent finishes and graded with stdlib `unittest`.

## Isolated mode (owner-approved 2026-11-02)

One-time, as root on the host: `sudo isolation/setup_isolation.sh` creates the no-login user `hopt-agent` and a
firewall chain that lets only that uid reach loopback (persisted by `hopt-agent-firewall.service`; `--remove` undoes it).
Then:

```
python run_probe.py --split heldout --isolated-user hopt-agent --allow-host opencode.ai \
    --pass-env OPENCODE_API_KEY --agent "<command reading $TASK_FILE>"
```

The agent runs as `hopt-agent`; its only way out is the runner's allowlisting CONNECT proxy (port 443, listed hosts only,
DNS done by the proxy). Before running, the runner refuses to start unless the user and firewall rule exist and the
held-out tests and reference solutions are unreadable by that user. After a run, leftover processes of the user are killed
and its files are chowned back. Per-run proxy counters (`allowed`, `denied`, `denied_hosts`) are in the result.
Tested on the AI device with fake agents: held-out unreadable, direct egress refused, allowed host works, other host 403,
timeout leaves no processes, an in-place fix is graded.

Limits: an allowed host can still be used to exfiltrate whatever the agent can read (it can read its work dir and the
passed env vars, not the repo or home of the main user); the proxy sees only hostnames, not content; tasks are small, single-file
Python bugs, so they measure "can this harness fix a bug and not break spec", not large-repo engineering;
6 tasks cannot support a statistical claim. `human_ratified` is false for this set.
