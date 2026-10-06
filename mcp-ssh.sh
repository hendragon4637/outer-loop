#!/bin/bash
# MCP stdio launcher for outer-loop (used as the remote command in an
# SSH-based Claude Desktop `mcpServers` entry). Loads the repo .env for
# shared keys, then pins the sh-specific vars on top.
set -euo pipefail

REPO_DIR="/opt/aipc/meta-outer-loop-system"

# Shared keys (provider keys, Langfuse, promptfoo, Zen, etc.).
if [ -f "$REPO_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_DIR/.env"
  set +a
fi

# Sh-specific: base_dir scope + stdio transport (defaults would demand a
# token and bind a port -- wrong for an SSH-piped process).
export OUTER_LOOP_MCP_BASE_DIR="$REPO_DIR/outer-loop-home"
export OUTER_LOOP_MCP_TRANSPORT=stdio

# Pin the good opencode (1.18.31) first: SSH launches inherit a minimal
# PATH whose `opencode` is the stale /usr/bin 1.17.13. Prepending the Node
# bin dir guarantees `which opencode` resolves to the NVM 1.18.31 build.
export PATH="/home/aipc/.nvm/versions/node/v22.22.1/bin:$PATH"

exec "$REPO_DIR/.venv/bin/python" -m outer_loop.mcp_server
