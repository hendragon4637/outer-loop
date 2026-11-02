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

Limits: same OS user (run as a separate user before trusting an untrusted agent); tasks are small, single-file
Python bugs, so they measure "can this harness fix a bug and not break spec", not large-repo engineering;
6 tasks cannot support a statistical claim. `human_ratified` is false for this set.
