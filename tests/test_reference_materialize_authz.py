"""reference_materialize authorization must not depend on runtime mode or transport.

Matrix: caller (no identity / bare scope / reviewer / builder+reviewer / builder)
x mode (observe / strict). Plus real transport subprocess tests (stdio observe,
stdio strict, HTTP strict) that also prove denied calls leave no files behind.
"""
import asyncio
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from outer_loop import mcp_roles
from outer_loop.reference_bank import ReferenceBank
from outer_loop.runtime_guardrails import RuntimeGuardViolation

REPO = Path(__file__).resolve().parent.parent


def _tok(scopes, client_id="c1"):
    return SimpleNamespace(client_id=client_id, scopes=scopes)


CALLERS = {
    "no_identity_stdio": (None, False),
    "bare_scope_only": (_tok(["outer-loop"]), False),
    "reviewer": (_tok(["outer-loop", "factory-reviewer"]), False),
    "builder_and_reviewer": (_tok(["outer-loop", "factory-builder", "factory-reviewer"]), False),
    "builder": (_tok(["outer-loop", "factory-builder"]), True),
}


@pytest.mark.parametrize("guard_mode", ["observe", "strict"])
@pytest.mark.parametrize("name", list(CALLERS))
def test_materialize_role_matrix_is_mode_independent(monkeypatch, guard_mode, name):
    from mcp.server.auth.middleware import auth_context

    token, allowed = CALLERS[name]
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", guard_mode)
    monkeypatch.setattr(auth_context, "get_access_token", lambda: token)

    def attempt():
        mcp_roles.authorize_tool("reference_materialize")
        return mcp_roles.require_authenticated_role("factory-builder")

    if allowed:
        assert attempt() == "c1"
    else:
        with pytest.raises(RuntimeGuardViolation):
            attempt()


def test_no_identity_denied_in_observe_with_no_fallback(monkeypatch):
    from mcp.server.auth.middleware import auth_context

    monkeypatch.delenv("OUTER_LOOP_RUNTIME_GUARDS", raising=False)  # default observe
    monkeypatch.setattr(auth_context, "get_access_token", lambda: None)
    with pytest.raises(RuntimeGuardViolation, match="AUTH_REQUIRED"):
        mcp_roles.authorize_tool("reference_materialize")
    with pytest.raises(RuntimeGuardViolation, match="AUTH_REQUIRED"):
        mcp_roles.require_authenticated_role("factory-builder")


def test_read_tools_still_work_without_identity_in_observe(monkeypatch):
    from mcp.server.auth.middleware import auth_context

    monkeypatch.delenv("OUTER_LOOP_RUNTIME_GUARDS", raising=False)
    monkeypatch.setattr(auth_context, "get_access_token", lambda: None)
    for tool in ("reference_search", "reference_get", "reference_preview", "reference_related"):
        mcp_roles.authorize_tool(tool)  # Principal read access unchanged


def test_actor_truth_table_and_no_mcp_path_to_evaluator_actor():
    allowed = ReferenceBank._allowed
    rows = {
        "w": {"access_tier": "worker_original"},
        "e": {"access_tier": "evaluator_only"},
        "x": {"access_tier": "metadata_only"},
    }
    assert allowed(rows["w"], "worker", original=True)
    assert allowed(rows["w"], "evaluator", original=True)
    assert not allowed(rows["w"], "principal", original=True)
    assert not allowed(rows["x"], "worker", original=True)
    for actor in ("principal", "worker", "reviewer", ""):
        assert not allowed(rows["e"], actor)
        assert not allowed(rows["e"], actor, original=True)
    assert allowed(rows["e"], "evaluator", original=True)
    src = (REPO / "outer_loop" / "mcp_server.py").read_text()
    assert 'actor="evaluator"' not in src and "actor='evaluator'" not in src


def _manifest(rid, tier):
    return {
        "reference_id": rid, "family_id": "fam-" + rid, "title": rid, "description": "sample",
        "domain": "data", "modality": "text", "license": "CC0-1.0", "access_tier": tier,
        "source_url": "https://example.org/" + rid, "source_revision": "v1", "publisher": "Example",
        "rights": {"retain_original": True, "create_previews": True, "allow_worker_source": True},
    }


@pytest.fixture()
def seeded(tmp_path):
    base = tmp_path / "home"
    base.mkdir()
    bank = ReferenceBank(base / "reference_bank")
    for rid, tier in (("ref-w", "worker_original"), ("ref-ev", "evaluator_only")):
        f = tmp_path / (rid + ".txt")
        f.write_text("bytes of " + rid)
        bank.ingest(f, _manifest(rid, tier))
    return base


def _env(base, mode, transport, port=None, builder=None, reviewer=None):
    e = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(base),
        "OUTER_LOOP_MCP_BASE_DIR": str(base), "OUTER_LOOP_MCP_TRANSPORT": transport,
        "OUTER_LOOP_SANDBOX_DISABLED": "1", "PYTHONPATH": str(REPO),
    }
    if mode:
        e["OUTER_LOOP_RUNTIME_GUARDS"] = mode
    if transport == "http":
        e.update(OUTER_LOOP_MCP_HOST="127.0.0.1", OUTER_LOOP_MCP_PORT=str(port),
                 OUTER_LOOP_MCP_TOKEN=builder, OUTER_LOOP_MCP_REVIEWER_TOKEN=reviewer)
    return e


async def _calls(session):
    async def call(name, args):
        res = await session.call_tool(name, args)
        return bool(res.isError), (res.content[0].text if res.content else "")

    out = {}
    out["mat_worker"] = await call("reference_materialize", {"reference_id": "ref-w", "worker_task_id": "t-1", "ttl_seconds": 60})
    out["mat_eval"] = await call("reference_materialize", {"reference_id": "ref-ev", "worker_task_id": "t-2", "ttl_seconds": 60})
    out["get_eval"] = await call("reference_get", {"reference_id": "ref-ev"})
    out["get_worker"] = await call("reference_get", {"reference_id": "ref-w"})
    return out


def _materialized_files(base):
    d = base / "reference_bank" / "materialized"
    return [] if not d.exists() else list(d.iterdir())


def _stdio(base, mode):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run():
        sp = StdioServerParameters(command=sys.executable, args=["-m", "outer_loop.mcp_server"],
                                   cwd=str(REPO), env=_env(base, mode, "stdio"))
        async with stdio_client(sp) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                return await _calls(s)

    return asyncio.run(asyncio.wait_for(run(), 90))


@pytest.mark.parametrize("mode", [None, "observe", "strict"])
def test_stdio_transport_can_never_materialize(seeded, mode):
    out = _stdio(seeded, mode)
    assert out["mat_worker"][0] and "AUTH" in out["mat_worker"][1]
    assert out["mat_eval"][0]
    assert out["get_eval"][0] and "denied" in out["get_eval"][1]
    assert not out["get_worker"][0]  # Principal read path still works
    assert _materialized_files(seeded) == []  # denied calls left no file behind


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _http_status(url, token):
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token:
        h["Authorization"] = "Bearer " + token
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}).encode()
    try:
        return urllib.request.urlopen(urllib.request.Request(url, body, h), timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


def test_http_transport_matrix_and_audit_attribution(seeded):
    import secrets
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    port, bt, rt = _free_port(), "T-" + secrets.token_urlsafe(24), "T-" + secrets.token_urlsafe(24)
    url = f"http://127.0.0.1:{port}/mcp"
    srv = subprocess.Popen([sys.executable, "-m", "outer_loop.mcp_server"], cwd=str(REPO),
                           env=_env(seeded, "strict", "http", port, bt, rt),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.25)
        assert _http_status(url, None) == 401 and _http_status(url, "junk") == 401

        async def as_token(tok):
            async with streamablehttp_client(url, headers={"Authorization": "Bearer " + tok}) as (r, w, _):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    return await _calls(s)

        rev = asyncio.run(as_token(rt))
        assert rev["mat_worker"][0] and "REVIEWER_SCOPE_DENIED" in rev["mat_worker"][1]
        assert _materialized_files(seeded) == []
        bld = asyncio.run(as_token(bt))
        assert not bld["mat_worker"][0]
        assert bld["mat_eval"][0] and "original denied" in bld["mat_eval"][1]
        assert bld["get_eval"][0]
    finally:
        srv.terminate()
        srv.wait(10)
    db = sqlite3.connect(seeded / "reference_bank" / "catalog.sqlite3")
    rows = db.execute("select success, detail from retrieval_audit where action='materialize' order by rowid").fetchall()
    assert (1, "task=t-1; caller=factory-builder") in rows
    assert any(s == 0 and "caller=factory-builder" in d for s, d in rows)
