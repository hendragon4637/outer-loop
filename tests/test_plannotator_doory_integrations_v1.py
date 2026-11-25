"""Non-invasive integration tests for Board projection and Doory MCP."""
import json
import os
from pathlib import Path

import pytest

from outer_loop.integrations import plannotator_board_v1 as board
from outer_loop.integrations import doory_mcp_v1 as doory


def fixture_project(path):
    return {
        "project_id": "PRJ-009", "title": "Citation integrity",
        "project_path": str(path), "thread_id": "msg_01M85GN51V92B4TVXJR46ND8NJ",
        "status": "running", "source_kind": "fies",
        "source_receipt_sha256": "a" * 64, "source_at": "2026-11-24T09:00:00+07:00",
    }


def test_schema_requires_evidence_and_rejects_fake_promotion(tmp_path):
    p = fixture_project(tmp_path)
    assert board.validate_snapshot({"schema_version": board.SCHEMA, "projects": [p]}) == [p]
    p["status"] = "promoted"
    with pytest.raises(ValueError, match="master_sha"):
        board.validate_snapshot({"schema_version": board.SCHEMA, "projects": [p]})
    p["master_sha"] = "c" * 40
    assert board.plan(board.validate_snapshot({"schema_version": board.SCHEMA, "projects": [p]}))[0]["column"] == "done"
    p["source_receipt_sha256"] = "SECRET"
    with pytest.raises(ValueError, match="source_receipt"):
        board.validate_snapshot({"schema_version": board.SCHEMA, "projects": [p]})


def test_plan_is_pure_and_does_not_create_ledger(tmp_path):
    p = fixture_project(tmp_path)
    state = tmp_path / "nonexistent.json"
    result = board.plan([p])
    assert result[0]["column"] == "in_progress"
    assert not state.exists()


def test_idempotent_sync_replay_and_update(tmp_path):
    p = fixture_project(tmp_path)
    state = tmp_path / "state" / "board.json"
    cards = {}
    calls = []

    def fake(args):
        calls.append(args)
        if args[0] == "list":
            return {"project": {"id": "project-1"}, "cards": list(cards.values())}
        if args[0] == "create":
            new = {"id": "crd_01M85GN51V92B4TVXJR46ND8NJ", "column": args[args.index("--column") + 1]}
            cards[new["id"]] = new
            return {"card": new}
        if args[0] == "move":
            assert args[args.index("--you") + 1] == "Review the factory evidence."
            card = cards[args[1]]
            card["column"] = args[2]
            return {"card": dict(card)}
        raise AssertionError(args)

    assert board.sync_once([p], state, fake)[0]["result"] == "SYNCED"
    assert board.sync_once([p], state, fake)[0]["result"] == "UNCHANGED"
    assert sum(args[0] == "create" for args in calls) == 1
    p["source_at"] = "2026-11-24T10:00:00+07:00"
    p["source_receipt_sha256"] = "b" * 64
    p["status"] = "await_external_review"
    assert board.sync_once([p], state, fake)[0]["result"] == "SYNCED"
    assert cards["crd_01M85GN51V92B4TVXJR46ND8NJ"]["column"] == "in_review"
    assert state.stat().st_mode & 0o077 == 0


def test_manual_override_and_stale_snapshot_preserved(tmp_path):
    p = fixture_project(tmp_path)
    state = tmp_path / "board.json"
    current = {"id": "crd_sample", "column": "todo"}

    def fake(args):
        if args[0] == "list":
            return {"project": {"id": "p1"}, "cards": [current]}
        if args[0] == "create":
            current["column"] = "in_progress"
            return {"card": dict(current)}
        pytest.fail("must not overwrite human changes")

    assert board.sync_once([p], state, fake)[0]["result"] == "SYNCED"
    current["column"] = "todo"  # person's move
    p["source_at"] = "2026-11-24T12:00:00+07:00"
    p["source_receipt_sha256"] = "b" * 64
    assert board.sync_once([p], state, fake)[0]["result"] == "HUMAN_MOVE_PRESERVED"


def test_missing_plannotator_project_fails_closed(tmp_path):
    p = fixture_project(tmp_path)
    with pytest.raises(RuntimeError, match="does not recognize"):
        board.sync_once([p], tmp_path / "state.json",
                        lambda _: {"project": None, "cards": []})


def test_apply_requires_explicit_flag(monkeypatch, tmp_path):
    monkeypatch.delenv("OUTER_LOOP_PLANNOTATOR_BOARD_SYNC", raising=False)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": board.SCHEMA,
                                    "projects": [fixture_project(tmp_path)]}))
    state = tmp_path / "state.json"
    assert board.main(["plan", "--manifest", str(manifest), "--state", str(state)]) == 0
    with pytest.raises(RuntimeError, match="disabled"):
        board.main(["apply", "--manifest", str(manifest), "--state", str(state),
                    "--allow-backfill"])
    assert not state.exists()


@pytest.mark.parametrize("url", [
    "https://evil.com/mcp", "http://192.168.1.14:18088/mcp",
    "http://127.0.0.1:18088/admin", "http://user:pass@127.0.0.1:18088/mcp",
    "http://127.0.0.1:18088/mcp?token=x", "http://127.0.0.1:18088/mcp#frag",
])
def test_doory_url_must_be_loopback_mcp(url):
    with pytest.raises(ValueError):
        doory.validate_url(url)


def test_doory_token_permissions(monkeypatch, tmp_path):
    p = tmp_path / "token"
    p.write_text("doory_test_token")
    p.chmod(0o644)
    with pytest.raises(PermissionError):
        doory.read_token(p)
    p.chmod(0o600)
    assert doory.read_token(p) == "doory_test_token"
    link = tmp_path / "link"
    link.symlink_to(p)
    with pytest.raises(PermissionError):
        doory.read_token(link)


def test_readonly_mcp_probe_never_calls_any_design_tool(monkeypatch):
    requested = []

    def fake(url, token, message, session=None):
        requested.append(message["method"])
        if message["method"] == "initialize":
            return {"result": {"protocolVersion": "2025-06-18"}}, "sid-test"
        if message["method"] == "notifications/initialized":
            return None, "sid-test"
        return {"result": {"tools": [{"name": "list_designs"}, {"name": "create_design"}]}}, "sid-test"

    monkeypatch.setattr(doory, "_response", fake)
    report = doory.probe("http://127.0.0.1:18088/mcp", "doory_secret")
    assert requested == ["initialize", "notifications/initialized", "tools/list"]
    assert report["executed_design_tools"] is False
    assert report["tools_visible"] == 2
    assert "secret" not in json.dumps(report)


def test_claude_desktop_config_has_no_token_or_unsafe_host_socket():
    config = json.loads(Path("deploy/doory/claude_desktop_mcp.json").read_text())
    server = config["mcpServers"]["doory-ai-device"]
    assert server["command"] == "ssh"
    assert "-T" in server["args"] and "BatchMode=yes" in server["args"]
    assert "token" not in json.dumps(config).lower()
    assert "docker.sock" not in json.dumps(config).lower()
