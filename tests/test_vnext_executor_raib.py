"""Regression coverage for opt-in Claude executor, evidence, Plannotator and RAIB vNext.

All tests use synthetic local data. They never launch Claude or touch production.
"""
import json
import zipfile

import pytest

from outer_loop import executor_evidence as ev
from outer_loop import executor_vnext as ex
from outer_loop import plannotator_dispatch_vnext as dispatcher
from outer_loop import raib_vnext as raib
from outer_loop import job_worker
from outer_loop.reference_bank import ReferenceBank, MAX_OBJECT_BYTES


REPORT_LINE = 'OUTER_LOOP_REPORT: {"status":"COMPLETE","head_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","tests":{"command":"make test","summary":"Ran 8 tests OK"}}'

def test_evidence_immutable_and_private(tmp_path):
    run = ev.EvidenceRun(tmp_path, "game", "run-1")
    item = run.record_bytes("artifacts/frame.png", b"\x89PNG\r\nfake", "native_capture")
    assert item["sha256"] == ev.digest(b"\x89PNG\r\nfake")
    assert run.verify()["verified"] == 1
    assert run.record_bytes("artifacts/frame.png", b"\x89PNG\r\nfake", "native_capture") == item
    with pytest.raises(ValueError):
        run.record_bytes("artifacts/frame.png", b"modified", "native_capture")
    with pytest.raises(ValueError):
        run.record_bytes("../escape.png", b"oops", "capture")
    assert not (tmp_path / "escape.png").exists()


def test_publisher_only_attaches_explicit_artifacts_and_verifies_reply(tmp_path, monkeypatch):
    run = ev.EvidenceRun(tmp_path, "game", "run-2")
    run.record_bytes("raw/claude-events.jsonl", b'{"secret":"private"}', "raw_events")
    run.record_bytes("artifacts/demo.png", b"image", "native_capture")
    messages = []
    def fake_cli(cli, session, action, payload):
        if action == "send_message":
            assert len(payload["attachments"]) == 2
            assert all("raw/" not in p for p in payload["attachments"])
            messages.append({"id": "msg_abc123", "body": payload["body"],
                             "attachments": payload["attachments"]})
            return {"message_id": "msg_abc123"}
        return {"thread": {"messages": messages}}
    monkeypatch.setattr(ev, "_plannotator", fake_cli)
    report = run.publish("msg_thread123")
    assert report["status"] == "MESSAGE_READ_BACK"
    assert report["attachment_rendering"] == "NOT_YET_GUI_VERIFIED"
    assert run.publish("msg_thread123") == report


def test_executor_queue_and_worker_route(tmp_path, monkeypatch):
    base = tmp_path
    workspace = base / "workspace" / "game"
    workspace.mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    monkeypatch.setattr(ex, "ensure_account", lambda: None)
    called = {}
    def fake_run(command, cwd, events, timeout):
        called["cwd"] = cwd
        called["cmd"] = command
        events.parent.mkdir(parents=True, exist_ok=True)
        events.write_text('{"type":"result","session_id":"session-demo-123","result":"passed","is_error":false}\n')
        return {"exit_code": 0, "session_id": "session-demo-123",
                "result": "passed\n" + REPORT_LINE, "is_error": False, "event_bytes": 89}
    monkeypatch.setattr(ex, "_run_claude", fake_run)
    monkeypatch.setattr(ex, "worktree_state", lambda ws: ("a" * 40, False))
    monkeypatch.setattr(ex, "trusted_make_test", lambda ws, sha, **k: {"pass": True, "tests_run": 8, "returncode": 0})
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT", "1")
    monkeypatch.setattr(ev.EvidenceRun, "publish",
                        lambda *a, **k: {"status": "MESSAGE_READ_BACK", "message_id": "msg_test"})
    a = ex.enqueue(base, project_id="game", run_id="r1", target="workspace",
                   task="Run tests", thread_id="msg_thread123")
    b = ex.enqueue(base, project_id="game", run_id="r1", target="workspace",
                   task="Run tests", thread_id="msg_thread123")
    assert a["job_id"] == b["job_id"]
    assert b["deduplicated"]
    with pytest.raises(ValueError):
        ex.enqueue(base, project_id="game", run_id="r1", target="workspace",
                   task="Different task", thread_id="msg_thread123")
    execute = job_worker.resolve("executor_vnext_run", base)
    result = execute(**a["args"])
    assert result["status"] == "SELF_EVALUATED_PASS"
    assert result["publication"] == "MESSAGE_READ_BACK"
    assert called["cwd"] == workspace
    assert "stream-json" in called["cmd"]
    assert (base / "executor-evidence" / "game" / "r1" / "manifest.json").is_file()


def test_legacy_agent_remains_retired(tmp_path):
    with pytest.raises(Exception, match="Retired legacy-agent"):
        job_worker.resolve("run_drive", tmp_path)


def test_dispatch_ignores_unmarked_and_unauthorized_messages(tmp_path, monkeypatch):
    (tmp_path / "workspace" / "demo").mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_ENABLE_EXECUTOR_VNEXT", "1")
    payload = json.dumps({"kind": "execute", "run_id": "run-1",
                          "task": "Build and verify"})
    msg = {"id": "msg_demo123", "body": "~~~outer-loop-exec-v1\n" + payload + "\n~~~",
           "author": {"kind": "human"}}
    seen = []
    def fake_cli(*args):
        return {"thread": {"messages": [
            {"id": "msg_ignored", "body": "please execute",
             "author": {"kind": "human"}}, msg]}}
    def fake_enqueue(*args, **kwargs):
        seen.append(kwargs)
        return {"job_id": "job001"}
    monkeypatch.setattr(dispatcher, "_plannotator", fake_cli)
    monkeypatch.setattr(dispatcher, "enqueue", fake_enqueue)
    config = {"schema_version": "executor-dispatch.v1", "threads": [
        {"thread_id": "msg_thread123", "project_id": "demo",
         "target": "workspace", "allow_human": True}]}
    results = dispatcher.poll_once(tmp_path, config)
    assert len(results) == 1 and results[0]["status"] == "ENQUEUED"
    assert len(seen) == 1
    assert dispatcher.poll_once(tmp_path, config) == []
    msg["author"]["kind"] = "agent"
    msg["id"] = "msg_demo124"
    results = dispatcher.poll_once(tmp_path, config)
    assert results[0]["status"].startswith("REJECTED:")
    assert len(seen) == 1


def _zip(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)


def test_additive_raib_package_and_materialization(tmp_path):
    bank_root = tmp_path / "reference_bank"
    base_bank = ReferenceBank(bank_root)
    fixture = tmp_path / "legacy-source.txt"
    fixture.write_text("A real reference")
    base_bank.ingest(fixture, {
        "reference_id": "legacy-wolf-001", "family_id": "legacy-wolf",
        "title": "Legacy Wolf Example", "description": "Wolf reference",
        "domain": "game", "modality": "document", "license": "CC0-1.0",
        "access_tier": "reviewable", "source_url": "owner-upload:synthetic",
        "source_revision": "v1", "publisher": "test",
        "rights": {"retain_original": True, "create_previews": True},
    })
    with base_bank._connect() as db:
        baseline = db.execute("SELECT COUNT(*) FROM reference_artifact").fetchone()[0]
    zip_path = tmp_path / "animal.zip"
    _zip(zip_path, {"models/wolf.glb": b"glTF example",
                    "animations/attack.json": b'{"clips":["attack"]}'})
    bank = raib.RAIBPackages(bank_root)
    assert bank.reindex_legacy()["legacy_rows"] == 1
    assert bank.search_legacy("wolf")[0]["reference_id"] == "legacy-wolf-001"
    assert bank.search_legacy("wolf", approved_only=True) == []
    entry = bank.ingest_zip(zip_path, title="Wolf animation",
                            description="Rigged quadruped attack",
                            source_url="owner-upload:quaternius",
                            source_revision="pinned-source-version", license="CC0-1.0",
                            rights_confirmed=True, tags="game animation")
    assert entry["quality_status"] == "PENDING"
    assert len(entry["members"]) == 2
    assert bank.verify(entry["package_id"])["verified"] == 2
    assert bank.search("wolf")[0]["package_id"] == entry["package_id"]
    assert bank.search("wolf", approved_only=True) == []
    with pytest.raises(ValueError, match="human confirmation"):
        bank.review_package(entry["package_id"], reviewed_manifest_hash=entry["manifest_hash"],
                            decision="APPROVE", reviewer="owner", approval_ref="test")
    with pytest.raises(ValueError, match="hash mismatch"):
        bank.review_package(entry["package_id"], reviewed_manifest_hash="0" * 64,
                            decision="APPROVE", reviewer="owner", approval_ref="test",
                            human_confirmed=True)
    approved = bank.review_package(entry["package_id"],
                                   reviewed_manifest_hash=entry["manifest_hash"],
                                   decision="APPROVE", reviewer="owner",
                                   approval_ref="explicit-synthetic-owner-review",
                                   human_confirmed=True)
    assert approved["quality_status"] == "APPROVED"
    assert approved["independent"] is False
    assert bank.search("wolf", approved_only=True)[0]["package_id"] == entry["package_id"]
    again = bank.ingest_zip(zip_path, title="Wolf animation",
                            description="Rigged quadruped attack",
                            source_url="owner-upload:quaternius",
                            source_revision="pinned-source-version", license="CC0-1.0",
                            rights_confirmed=True)
    assert again["package_id"] == entry["package_id"]
    prepared = bank.materialize(entry["package_id"], "job123")
    assert len(prepared["paths"]) == 2
    derivative = tmp_path / "wolf-preview.png"
    derivative.write_bytes(b"real renderer output placeholder for test")
    d = bank.register_derivative(entry["package_id"], "models/wolf.glb",
                                 derivative, {"angle": 90}, renderer="test-renderer",
                                 tool_version="1.0", kind="source-derived-render")
    assert d["quality_status"] == "PENDING"
    with base_bank._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM reference_artifact").fetchone()[0] == baseline
    assert MAX_OBJECT_BYTES == 64 * 1024 * 1024


@pytest.mark.parametrize("name", ["../escape.txt", "/absolute.txt", ".hidden", "a/../b.txt"])
def test_unsafe_zip_members_refused(tmp_path, name):
    root = tmp_path / "bank"
    root.mkdir()
    zpath = tmp_path / "unsafe.zip"
    _zip(zpath, {name: b"bad"})
    bank = raib.RAIBPackages(root)
    with pytest.raises(ValueError, match="unsafe"):
        bank.ingest_zip(zpath, title="bad", description="", source_url="owner-upload:bad",
                        source_revision="v1", license="CC0-1.0", rights_confirmed=True)


def test_raib_rejects_missing_rights(tmp_path):
    root = tmp_path / "bank"
    root.mkdir()
    zpath = tmp_path / "good.zip"
    _zip(zpath, {"good.txt": b"safe"})
    bank = raib.RAIBPackages(root)
    with pytest.raises(ValueError, match="rights"):
        bank.ingest_zip(zpath, title="bad", description="", source_url="owner-upload:bad",
                        source_revision="v1", license="CC0", rights_confirmed=False)


def test_sealed_cas_preserves_old_object_and_directory_modes(tmp_path):
    from io import BytesIO
    from stat import S_IMODE

    bank = raib.RAIBPackages(tmp_path)
    original = b"legacy sealed bytes"
    digest, _ = bank._store_stream(BytesIO(original), 256)
    old = bank.blob_path(digest)
    old_stat = old.stat()
    old.parent.chmod(0o550)
    bank.objects.chmod(0o555)
    same_shard = next(raw for n in range(4096)
                      if raib.sha(raw := str(n).encode())[:2] == digest[:2])
    new_shard = b"another asset"
    assert raib.sha(new_shard)[:2] != digest[:2]
    for raw, mode in [(same_shard, 0o550), (new_shard, 0o555), (original, 0o550)]:
        key, _ = bank._store_stream(BytesIO(raw), 256)
        path = bank.blob_path(key)
        assert path.read_bytes() == raw
        assert S_IMODE(path.stat().st_mode) == 0o400
        assert S_IMODE(path.parent.stat().st_mode) == mode
        assert S_IMODE(bank.objects.stat().st_mode) == 0o555
    assert old.stat().st_ino == old_stat.st_ino
    assert old.read_bytes() == original


def test_sealed_cas_reseals_on_link_failure(tmp_path, monkeypatch):
    from io import BytesIO
    from stat import S_IMODE

    bank = raib.RAIBPackages(tmp_path)
    bank.objects.chmod(0o555)
    payload = b"failed link"
    target = bank.blob_path(raib.sha(payload))

    def fail_link(*args, **kwargs):
        assert S_IMODE(target.parent.stat().st_mode) == 0o755
        raise OSError("synthetic link failure")

    monkeypatch.setattr(raib.os, "link", fail_link)
    with pytest.raises(OSError, match="synthetic link failure"):
        bank._store_stream(BytesIO(payload), 256)
    assert S_IMODE(bank.objects.stat().st_mode) == 0o555
    assert S_IMODE(target.parent.stat().st_mode) == 0o555
    assert not target.exists()
    assert not list((tmp_path / "processing-vnext").iterdir())
