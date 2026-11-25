"""Doory MCP: loopback-only, token-file-based readiness and read-only tool discovery.

This module does not start Docker, create designs or alter Executor MCP config.
Doory is deployed as an independent optional service; only an authorized MCP
client receives its own least-privilege user token.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def validate_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost") or
            parsed.username or parsed.password or parsed.query or parsed.fragment or
            parsed.path != "/mcp" or not parsed.port):
        raise ValueError("Doory MCP must use explicit local http://127.0.0.1:PORT/mcp")
    return "http://127.0.0.1:" + str(parsed.port) + "/mcp"


def read_token(token_file: Path) -> str:
    if token_file.is_symlink():
        raise PermissionError("Doory token file must not be symlink")
    data = token_file.stat()
    if not stat.S_ISREG(data.st_mode) or stat.S_IMODE(data.st_mode) & 0o077:
        raise PermissionError("Doory token file must be regular, owner-only (0600)")
    if data.st_uid != os.getuid():
        raise PermissionError("Doory token must belong to invoking user")
    token = token_file.read_text(encoding="utf-8").strip()
    if not token.startswith("doory_") or len(token) > 2048 or "\n" in token or "\r" in token:
        raise ValueError("invalid Doory token format")
    return token


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Doory MCP redirect refused")


def _response(url: str, token: str, message: dict[str, Any],
              session: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": "Bearer " + token,
        "MCP-Protocol-Version": "2025-06-18",
    }
    if session:
        headers["Mcp-Session-Id"] = session
    data = json.dumps(message, separators=(",", ":")).encode()
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with opener.open(req, timeout=12) as r:
            payload = r.read(512 * 1024).decode("utf-8", errors="replace")
            content_type = r.headers.get("Content-Type", "")
            new_session = r.headers.get("Mcp-Session-Id") or session
    except urllib.error.HTTPError as e:
        # Never print the server's response, which can include credentials.
        raise RuntimeError("Doory MCP HTTP error " + str(e.code)) from None
    except urllib.error.URLError:
        raise RuntimeError("Doory MCP unavailable") from None
    if not payload.strip():
        return None, new_session
    if "text/event-stream" in content_type:
        values = [line[5:].strip() for line in payload.splitlines() if line.startswith("data:")]
        for value in values:
            try:
                reply = json.loads(value)
                if isinstance(reply, dict) and reply.get("id") == message.get("id"):
                    return reply, new_session
            except json.JSONDecodeError:
                continue
        raise RuntimeError("Doory MCP event stream lacked requested response")
    try:
        reply = json.loads(payload)
    except json.JSONDecodeError:
        raise RuntimeError("Doory MCP sent invalid JSON") from None
    return reply, new_session


def probe(url: str, token: str) -> dict[str, Any]:
    """Read-only MCP initialize and list-tools; never execute a design tool."""
    url = validate_url(url)
    hello, session = _response(url, token, {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "outer-loop-doory-certifier", "version": "1"}},
    })
    if not isinstance(hello, dict) or not isinstance(hello.get("result"), dict):
        raise RuntimeError("Doory MCP initialize failed")
    _response(url, token, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
    listed, _ = _response(url, token, {"jsonrpc": "2.0", "id": 2,
                                     "method": "tools/list", "params": {}}, session)
    if not isinstance(listed, dict) or not isinstance(listed.get("result"), dict):
        raise RuntimeError("Doory MCP tools/list failed")
    tools = listed["result"].get("tools")
    if not isinstance(tools, list):
        raise RuntimeError("Doory MCP tool catalog invalid")
    names = [x.get("name") for x in tools if isinstance(x, dict) and isinstance(x.get("name"), str)]
    return {"transport": "streamable_http", "endpoint": url, "initialized": True,
            "tools_visible": len(names), "tool_names": names,
            "authentication": "permission_scoped_token", "executed_design_tools": False}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("check", "probe"))
    ap.add_argument("--url", default=os.getenv("OUTER_LOOP_DOORY_MCP_URL",
                                              "http://127.0.0.1:18088/mcp"))
    ap.add_argument("--token-file", type=Path, default=Path(os.path.expanduser(
        "~/.config/outer-loop/doory-principal.token")))
    args = ap.parse_args(argv)
    url = validate_url(args.url)
    token = read_token(args.token_file)
    report = {"endpoint": url, "token_file_owner_only": True,
              "service_independent": True, "factory_modified": False,
              "mode": args.action}
    if args.action == "probe":
        report.update(probe(url, token))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
