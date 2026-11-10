import base64
import hashlib
import http.client
import importlib.util
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

PORTAL = Path(__file__).resolve().parents[1] / "deploy" / "human_portal" / "portal.py"
USER, PASSWORD = "tester", "pw-for-test-only"
AUTH = {"Authorization": "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()}


@pytest.fixture()
def server(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<h1>perf</h1>")
    (tmp_path / "kpi.json").write_text('{"a":1}')
    (tmp_path / "secret.txt").write_text("SECRET")
    monkeypatch.setenv("PORTAL_USER", USER)
    monkeypatch.setenv("PORTAL_PASSWORD_SHA256", hashlib.sha256(PASSWORD.encode()).hexdigest())
    monkeypatch.setenv("PERF_DASHBOARD_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("portal_under_test", PORTAL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # must not start a server on import
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def get(port, path, auth=True):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", path, headers=AUTH if auth else {})
    r = c.getresponse()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()


def test_performance_requires_auth(server):
    for p in ("/performance/", "/performance/kpi.json", "/performance/manifest.json"):
        assert get(server, p, auth=False)[0] == 401


def test_performance_served_with_security_headers(server):
    s, h, b = get(server, "/performance/")
    assert s == 200 and b == b"<h1>perf</h1>" and h["cache-control"] == "no-store"
    assert "default-src 'none'" in h["content-security-policy"] and h["x-content-type-options"] == "nosniff"
    assert get(server, "/performance/kpi.json")[2] == b'{"a":1}'
    assert get(server, "/performance")[0] == 301


def test_missing_file_404_and_no_traversal_or_other_files(server):
    assert get(server, "/performance/manifest.json")[0] == 404
    for p in ("/performance/secret.txt", "/performance/../secret.txt", "/performance/%2e%2e/secret.txt", "/performance/index.html/../secret.txt"):
        s, _, b = get(server, p)
        assert b"SECRET" not in b


def test_health_and_navigation_unchanged_and_link_present(server):
    assert get(server, "/health", auth=False) == (200, get(server, "/health", auth=False)[1], b"ok")
    s, _, b = get(server, "/")
    assert s == 200 and b"/performance/" in b and b"Artifact evidence" in b
