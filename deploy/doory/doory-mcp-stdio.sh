#!/usr/bin/env bash
# Install to /home/aipc/.local/bin/doory-mcp-stdio (mode 0700).
# SSH stdio -> local Doory Streamable HTTP, token never in argv or JSON.
set -euo pipefail
umask 077
TOKEN_FILE="/home/aipc/.config/outer-loop/doory-principal.token"
MCP_REMOTE="/home/aipc/.local/bin/mcp-remote"
DOORY_URL="http://127.0.0.1:18088/mcp"
if [[ ! -x "${MCP_REMOTE}" || ! -f "${TOKEN_FILE}" || -L "${TOKEN_FILE}" ]]; then
  printf 'Doory bridge not provisioned (tool or token missing)\n' >&2
  exit 3
fi
if [[ "$(stat -c '%u' "${TOKEN_FILE}")" != "$(id -u)" ]]; then
  printf 'Doory token owner mismatch\n' >&2
  exit 3
fi
PERMS="$(stat -c '%a' "${TOKEN_FILE}")"
if [[ "${PERMS}" != "600" && "${PERMS}" != "400" ]]; then
  printf 'Doory token must have mode 0600 or 0400\n' >&2
  exit 3
fi
DOORY_AUTH_HEADER="Bearer $(cat -- "${TOKEN_FILE}")"
if [[ "${DOORY_AUTH_HEADER}" != "Bearer doory_"* ]]; then
  printf 'Invalid Doory token\n' >&2
  exit 3
fi
export DOORY_AUTH_HEADER
# Literal placeholder expanded by mcp-remote at runtime. No plaintext token
# in SSH command, Claude Desktop config, or child-process argument list.
exec "${MCP_REMOTE}" "${DOORY_URL}" --transport http-only --header 'Authorization:${DOORY_AUTH_HEADER}'
