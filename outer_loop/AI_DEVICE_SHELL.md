# AI-device shell from Claude Desktop

`outer_loop/shell_mcp.py` gives the principal agent one tool, `shell_run`, on the AI device. It is the
general alternative to the six fixed actions in `CLAUDE_DESKTOP_LAN_SETUP_GUIDE.md`: it reuses the SSH alias
and install you already have (`/opt/aipc/meta-outer-loop-system`, user `aipc`) and needs no root bootstrap.

## One-time setup (human, about 5 minutes)

1. Pull this branch on the AI device and restart nothing yet:
   `cd /opt/aipc/meta-outer-loop-system && git pull && .venv/bin/pip install -e .`
2. In `claude_desktop_config.json` add a second entry next to your existing outer-loop one. Use the same
   command and alias as that entry, with the launcher swapped:
   `"ai-device-shell": { "command": "<same as your outer-loop entry>", "args": [ ... "/opt/aipc/meta-outer-loop-system/mcp-shell-ssh.sh" ] }`
3. Restart Claude Desktop. The `shell_run` tool should appear.

## Rules

- Runs as the SSH user. `as_root=true` uses `sudo -n` and needs `human_confirmed=true` and `approved_by=<your name>`.
  Root works only if that user has passwordless sudo; otherwise it fails and nothing is run.
- Every call is logged to `outer-loop-home/.rails/shell_actions.jsonl` (first 500 characters of the command, exit code, root or not).
  Root attempts, allowed or refused, also appear in the weekly human-actions digest.
- Off: `OUTER_LOOP_SHELL_MCP=0` in `.env`, then start a new Desktop session; or delete the Desktop entry.
- Do not put secrets in a command line.

## Deploy runbook (what the agent runs through `shell_run`)

```
cd /opt/aipc/meta-outer-loop-system
git rev-parse HEAD                      # record the old SHA for rollback
git fetch origin && git merge --ff-only origin/master
.venv/bin/pip install -e .
.venv/bin/python -m outer_loop.scenarios.run_all
systemctl --user restart outer-loop-worker.service
```

Rollback: check out the recorded old SHA, run `pip install -e .` again and restart the worker. A new Desktop session starts a fresh MCP server.
