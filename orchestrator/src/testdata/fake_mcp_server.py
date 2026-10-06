#!/usr/bin/env python3
"""Minimal fake MCP stdio server, just enough to smoke-test mcpclient.go's
protocol handling (initialize handshake + tools/call framing, both the
structuredContent and plain-JSON-text response shapes) without needing a
real outer_loop server. Not part of the delivered wrapper -- test-only."""
import json
import sys

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    method = req.get("method")
    req_id = req.get("id")

    if method == "initialize":
        send({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2024-11-05", "capabilities": {}, "serverInfo": {"name": "fake", "version": "0"}}})
    elif method == "notifications/initialized":
        pass  # no response for a notification
    elif method == "tools/call":
        name = req["params"]["name"]
        args = req["params"].get("arguments", {})
        if name == "echo_text":
            send({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps({"echoed": args})}]}})
        elif name == "job_status":
            send({"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps({"status": "done", "result": {"ok": True}})}]}})
        elif name == "boom":
            send({"jsonrpc": "2.0", "id": req_id, "result": {"isError": True, "content": [{"type": "text", "text": "simulated tool error"}]}})
        else:
            send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"unknown tool {name}"}})
    if method == "shutdown":
        break
