#!/bin/bash
# MCP stdio launcher for the AI-device shell (see outer_loop/shell_mcp.py). Same pattern as
# mcp-ssh.sh: add a second Claude Desktop `mcpServers` entry that runs this over the existing SSH alias.
set -euo pipefail

REPO_DIR="/opt/aipc/meta-outer-loop-system"

if [ -f "$REPO_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$REPO_DIR/.env"
  set +a
fi

export OUTER_LOOP_MCP_BASE_DIR="$REPO_DIR/outer-loop-home"
export PATH="/home/aipc/.nvm/versions/node/v22.22.1/bin:$PATH"

exec "$REPO_DIR/.venv/bin/python" -m outer_loop.shell_mcp
