from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from outer_loop.integrations.projections import (
    GotifyClient, PlaneClient, ProjectionStore, deliver_gotify, deliver_plane,
    enqueue_from_fies, safe_projection,
)
from outer_loop.intelligence.store import FIESStore


class Handler(BaseHTTPRequestHandler):
    posts = []
    status = 200
    def log_message(self, *args):
        pass
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.__class__.posts.append((self.path, self.headers, self.rfile.read(length)))
        self.send_response(self.__class__.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if "/message?" in self.path:
            self.wfile.write(b'{"id":17}')
        else:
            self.wfile.write(b'{"id":"plane-item-1"}')


@pytest.fixture
def server():
    Handler.posts, Handler.status = [], 200
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    t.join()


def event(store, event_type="capability.artifact_registered", run_id="run-1"):
    return store.record_event(
        event_type,
        {"artifact_sha256": "a" * 64, "prompt": "SECRET", "run_id": run_id},
        project_id="pilot", run_id=run_id,
    )


def test_projection_redacts_unapproved_payload(tmp_path):
    raw = event(FIESStore(tmp_path))
    safe = safe_projection(raw)
    assert "prompt" not in safe
    assert safe["payload_sha256"] == raw["payload_sha256"]


def test_fies_reader_is_read_only(tmp_path):
    store, outbox = FIESStore(tmp_path), ProjectionStore(tmp_path)
    event(store)
    db = tmp_path / "intelligence" / "fies.sqlite3"
    before = db.stat().st_mtime_ns
    enqueue_from_fies(tmp_path, outbox, plane_enabled=False)
    assert db.stat().st_mtime_ns == before


def test_enqueue_is_idempotent_and_allowlisted(tmp_path):
    store, outbox = FIESStore(tmp_path), ProjectionStore(tmp_path)
    event(store)
    store.record_event("private.prompt", {"secret": "x"})
    # The allowlisted event was enqueued post-commit; backfill is idempotent.
    assert enqueue_from_fies(tmp_path, outbox, plane_enabled=True) == 0
    assert outbox.db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 2


def test_gotify_delivery_and_restart_dedup(tmp_path, server):
    store, outbox = FIESStore(tmp_path), ProjectionStore(tmp_path)
    event(store)
    enqueue_from_fies(tmp_path, outbox, plane_enabled=False)
    assert deliver_gotify(outbox, GotifyClient(server, "token")) == 1
    assert deliver_gotify(outbox, GotifyClient(server, "token")) == 0
    assert len(Handler.posts) == 1
    assert b"SECRET" not in Handler.posts[0][2]


def test_gotify_outage_is_nonblocking_and_token_redacted(tmp_path):
    store, outbox = FIESStore(tmp_path), ProjectionStore(tmp_path)
    event(store)
    enqueue_from_fies(tmp_path, outbox, plane_enabled=False)
    assert deliver_gotify(outbox, GotifyClient("http://127.0.0.1:1", "very-secret-token", timeout=.1)) == 0
    row = outbox.db.execute("SELECT * FROM deliveries").fetchone()
    assert row["status"] == "pending"
    assert "very-secret-token" not in row["last_error"]


def test_plane_401_is_clear_and_key_not_leaked(tmp_path, server):
    Handler.status = 401
    client = PlaneClient(server, "plane-secret", "ws", "project")
    with pytest.raises(PermissionError, match="401") as err:
        client.create_work_item("x", "y")
    assert "plane-secret" not in str(err.value)


def test_plane_mapping_prevents_duplicate_work_items(tmp_path, server):
    store, outbox = FIESStore(tmp_path), ProjectionStore(tmp_path)
    event(store, run_id="same-run")
    enqueue_from_fies(tmp_path, outbox, plane_enabled=True)
    client = PlaneClient(server, "plane-secret", "ws", "project")
    assert deliver_plane(outbox, client) == 1
    assert deliver_plane(outbox, client) == 0
    assert len(Handler.posts) == 1
    mapping = outbox.mapping("same-run")
    assert mapping["work_item_id"] == "plane-item-1"


def test_plane_replayed_event_reuses_mapping(tmp_path, server):
    store, outbox = FIESStore(tmp_path), ProjectionStore(tmp_path)
    event(store, run_id="same-run")
    event(store, event_type="outer_loop.external_review_completed", run_id="same-run")
    enqueue_from_fies(tmp_path, outbox, plane_enabled=True)
    client = PlaneClient(server, "plane-secret", "ws", "project")
    assert deliver_plane(outbox, client) == 2
    assert len(Handler.posts) == 1


def test_secret_file_requires_owner_only_permissions(tmp_path, monkeypatch):
    from outer_loop.integrations.projections import _secret
    p = tmp_path / "token"
    p.write_text("secret")
    p.chmod(0o644)
    with pytest.raises(PermissionError):
        _secret(str(p))
    p.chmod(0o600)
    assert _secret(str(p)) == "secret"


def test_fies_commit_survives_projection_outbox_failure(tmp_path, monkeypatch):
    from outer_loop.integrations import projections
    monkeypatch.setattr(projections.ProjectionStore, "enqueue", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    stored = FIESStore(tmp_path).record_event("campaign.status", {"status": "running"})
    assert FIESStore(tmp_path).list_events(event_type="campaign.status")[0]["event_id"] == stored["event_id"]
