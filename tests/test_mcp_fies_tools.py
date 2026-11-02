"""FIES MCP tools: human decisions are gated and logged; the read/record path works end to end."""
import json
import os
import subprocess
import sys

CLIENT = r'''
import asyncio, json
from outer_loop import mcp_server as m

def call(n, a=None):
    try:
        return json.loads(asyncio.run(m.mcp.call_tool(n, a or {}))[0].text)
    except Exception as e:
        return {"ERROR": str(e)[:300]}

out = {}
out["status"] = call("fies_status")
out["approve_unconfirmed"] = call("fies_approve", {"experiment_id": "x", "approver": "Hendra", "rationale": "r", "decision": "approve"})
out["approve_machine"] = call("fies_approve", {"experiment_id": "x", "approver": "claude", "rationale": "r", "decision": "approve", "human_confirmed": True})
out["publish_unconfirmed"] = call("harness_experience_publish", {"experiment_id": "x", "approved_by": "Hendra", "approval_ref": "ref", "lesson": "l", "scope": "s"})
out["dataset_unconfirmed"] = call("fies_dataset_publish", {"dataset_id": "d", "version": "1", "purpose": "p", "cases": [], "approved_by": "Hendra"})
out["si_bad_project"] = call("self_improvement_create", {"project_id": "nope", "title": "t", "objective": "o"})
print(json.dumps(out))
'''


def test_fies_mcp_tools(tmp_path):
    env = {**os.environ, "OUTER_LOOP_MCP_BASE_DIR": str(tmp_path), "OUTER_LOOP_MCP_TRANSPORT": "stdio"}
    r = subprocess.run([sys.executable, "-c", CLIENT], capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr[-800:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert "ERROR" not in out["status"]
    assert "NEEDS_HUMAN_CONFIRMATION" in out["approve_unconfirmed"]["ERROR"]
    assert "NEEDS_HUMAN_NAME" in out["approve_machine"]["ERROR"]
    assert "NEEDS_HUMAN_CONFIRMATION" in out["publish_unconfirmed"]["ERROR"]
    assert "NEEDS_HUMAN_CONFIRMATION" in out["dataset_unconfirmed"]["ERROR"]
    assert "no such project" in out["si_bad_project"]["ERROR"]
    log = (tmp_path / ".rails" / "human_actions.jsonl").read_text()
    assert log.count('"ok": false') >= 4
