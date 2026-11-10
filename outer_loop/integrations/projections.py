"""Replay-safe, non-authoritative Gotify and Plane projections.

FIES remains the source of truth. This module reads allowlisted events, stores a
separate durable cursor/outbox, redacts payloads, and treats every remote outage
as retryable. It never writes approvals, evaluations, or promotion state.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


ALLOWLIST = {
    "capability.artifact_registered": ("Artifact registered", 2),
    "outer_loop.external_review_completed": ("Factory review completed", 5),
    "playbook_activation.activated": ("Playbook activated", 5),
    "campaign.status": ("Campaign status changed", 3),
    "campaign.iteration_failed": ("Campaign blocked", 8),
    "frozen_review.candidate_registered": ("Frozen candidate registered", 2),
    "frozen_review.review_recorded": ("Independent review recorded", 5),
    "frozen_review.owner_decision_recorded": ("Owner decision recorded", 5),
}
SAFE_FIELDS = {
    "artifact_sha256", "artifact_id", "campaign_id", "generation", "run_id",
    "scenario_id", "status", "verdict", "project_id", "commit_sha", "dataset",
}
MAX_ERROR = 300


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def safe_projection(event: dict[str, Any]) -> dict[str, Any]:
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    safe = {k: payload[k] for k in sorted(SAFE_FIELDS) if k in payload and isinstance(payload[k], (str, int, float, bool))}
    safe.update({
        "event_id": event["event_id"],
        "event_type": event["event_type"],
        "occurred_at": event.get("occurred_at"),
        "project_id": event.get("project_id"),
        "run_id": event.get("run_id"),
        "payload_sha256": event.get("payload_sha256"),
    })
    return safe


class ProjectionStore:
    def __init__(self, base_dir: str | Path):
        self.path = Path(base_dir) / "integrations" / "projections.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS deliveries(
          target TEXT NOT NULL, event_id TEXT NOT NULL, event_type TEXT NOT NULL,
          safe_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
          next_attempt REAL NOT NULL DEFAULT 0, external_id TEXT,
          last_error TEXT, updated_at REAL NOT NULL,
          PRIMARY KEY(target,event_id)
        );
        CREATE TABLE IF NOT EXISTS plane_mappings(
          factory_key TEXT PRIMARY KEY, workspace_slug TEXT NOT NULL,
          project_id TEXT NOT NULL, work_item_id TEXT NOT NULL,
          event_id TEXT NOT NULL, updated_at REAL NOT NULL
        );
        """)

    def enqueue(self, target: str, event: dict[str, Any]) -> bool:
        safe = safe_projection(event)
        raw = _canonical(safe)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        with self.db:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO deliveries(target,event_id,event_type,safe_json,payload_sha256,updated_at) VALUES(?,?,?,?,?,?)",
                (target, event["event_id"], event["event_type"], raw, digest, time.time()),
            )
        return bool(cur.rowcount)

    def pending(self, target: str, limit: int = 50) -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM deliveries WHERE target=? AND status='pending' AND next_attempt<=? ORDER BY updated_at LIMIT ?",
            (target, time.time(), limit),
        ).fetchall()

    def delivered(self, target: str, event_id: str, external_id: str) -> None:
        with self.db:
            self.db.execute(
                "UPDATE deliveries SET status='delivered',external_id=?,last_error=NULL,updated_at=? WHERE target=? AND event_id=?",
                (external_id, time.time(), target, event_id),
            )

    def failed(self, target: str, event_id: str, error: str) -> None:
        row = self.db.execute("SELECT attempts FROM deliveries WHERE target=? AND event_id=?", (target, event_id)).fetchone()
        attempts = int(row["attempts"]) + 1
        delay = min(3600, 2 ** min(attempts, 10))
        with self.db:
            self.db.execute(
                "UPDATE deliveries SET attempts=?,next_attempt=?,last_error=?,updated_at=? WHERE target=? AND event_id=?",
                (attempts, time.time() + delay, error[:MAX_ERROR], time.time(), target, event_id),
            )

    def mapping(self, factory_key: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM plane_mappings WHERE factory_key=?", (factory_key,)).fetchone()

    def map_plane(self, factory_key: str, workspace: str, project: str, work_item: str, event_id: str) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO plane_mappings VALUES(?,?,?,?,?,?)",
                (factory_key, workspace, project, work_item, event_id, time.time()),
            )

    def summary(self) -> dict[str, Any]:
        rows = self.db.execute("SELECT target,status,count(*) AS n FROM deliveries GROUP BY target,status").fetchall()
        return {"deliveries": [dict(r) for r in rows], "path": str(self.path)}


class GotifyClient:
    def __init__(self, base_url: str, token: str, timeout: float = 5):
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.timeout = timeout

    def send(self, title: str, message: str, priority: int) -> str:
        data = urllib.parse.urlencode({"title": title, "message": message, "priority": priority}).encode()
        url = self.base_url + "/message?token=" + urllib.parse.quote(self.token, safe="")
        req = urllib.request.Request(url, data=data, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                body = json.load(res)
        except Exception as exc:
            raise RuntimeError(f"Gotify delivery failed: {type(exc).__name__}") from None
        return str(body["id"])


class PlaneClient:
    def __init__(self, base_url: str, api_key: str, workspace: str, project_id: str, timeout: float = 5):
        self.base_url, self.api_key = base_url.rstrip("/"), api_key.strip()
        self.workspace, self.project_id, self.timeout = workspace, project_id, timeout

    def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        data = _canonical(body).encode() if body is not None else None
        req = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers={"X-API-Key": self.api_key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                return json.load(res)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise PermissionError(f"Plane authorization failed ({exc.code})") from None
            raise RuntimeError(f"Plane request failed ({exc.code})") from None
        except Exception as exc:
            raise RuntimeError(f"Plane request failed: {type(exc).__name__}") from None

    def create_work_item(self, name: str, description_html: str) -> str:
        path = f"/api/v1/workspaces/{self.workspace}/projects/{self.project_id}/work-items/"
        result = self._request("POST", path, {"name": name, "description_html": description_html})
        return str(result["id"])


def _read_allowlisted_fies_events(base_dir: str | Path, limit: int = 10000) -> list[dict[str, Any]]:
    """Read existing evidence through SQLite read-only mode.

    Do not instantiate FIESStore here: its initialization and WAL pragma are
    intentionally write-capable. Projection must never mutate FIES, even as a
    side effect of opening the database.
    """
    db_path = (Path(base_dir) / "intelligence" / "fies.sqlite3").resolve()
    uri = f"file:{urllib.parse.quote(str(db_path), safe='/')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        marks = ",".join("?" for _ in ALLOWLIST)
        rows = conn.execute(
            f"SELECT * FROM events WHERE event_type IN ({marks}) ORDER BY occurred_at DESC LIMIT ?",
            (*ALLOWLIST.keys(), limit),
        ).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload_json"])} for row in rows]
    finally:
        conn.close()


def enqueue_from_fies(base_dir: str | Path, outbox: ProjectionStore, *, plane_enabled: bool) -> int:
    count = 0
    for event in _read_allowlisted_fies_events(base_dir):
        count += outbox.enqueue("gotify", event)
        if plane_enabled:
            count += outbox.enqueue("plane", event)
    return count


def deliver_gotify(outbox: ProjectionStore, client: GotifyClient, limit: int = 50) -> int:
    delivered = 0
    for row in outbox.pending("gotify", limit):
        safe = json.loads(row["safe_json"])
        title, priority = ALLOWLIST[row["event_type"]]
        run = safe.get("run_id") or safe.get("campaign_id") or safe["event_id"]
        message = f"{row['event_type']} | ref={run} | evidence={safe.get('payload_sha256') or row['payload_sha256']}"
        try:
            external_id = client.send(title, message, priority)
            outbox.delivered("gotify", row["event_id"], external_id)
            delivered += 1
        except Exception as exc:
            outbox.failed("gotify", row["event_id"], str(exc))
    return delivered


def deliver_plane(outbox: ProjectionStore, client: PlaneClient, limit: int = 50) -> int:
    delivered = 0
    for row in outbox.pending("plane", limit):
        safe = json.loads(row["safe_json"])
        factory_key = str(safe.get("run_id") or safe.get("scenario_id") or safe["event_id"])
        existing = outbox.mapping(factory_key)
        if existing:
            outbox.delivered("plane", row["event_id"], existing["work_item_id"])
            delivered += 1
            continue
        title, _ = ALLOWLIST[row["event_type"]]
        description = (
            f"<p>Non-authoritative projection from immutable factory evidence.</p>"
            f"<p>Factory ref: {factory_key}</p><p>FIES event: {safe['event_id']}</p>"
            f"<p>Evidence hash: {safe.get('payload_sha256') or row['payload_sha256']}</p>"
        )
        try:
            wid = client.create_work_item(f"{title}: {factory_key}"[:255], description)
            outbox.map_plane(factory_key, client.workspace, client.project_id, wid, row["event_id"])
            outbox.delivered("plane", row["event_id"], wid)
            delivered += 1
        except Exception as exc:
            outbox.failed("plane", row["event_id"], str(exc))
    return delivered


def _secret(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file() or p.stat().st_mode & 0o077:
        raise PermissionError(f"secret file must exist with owner-only permissions: {p}")
    return p.read_text().strip()


def run_once(base_dir: str | Path) -> dict[str, Any]:
    outbox = ProjectionStore(base_dir)
    gotify_token = _secret(os.getenv("FACTORY_GOTIFY_TOKEN_FILE"))
    plane_token = _secret(os.getenv("FACTORY_PLANE_TOKEN_FILE"))
    plane_enabled = bool(plane_token and os.getenv("FACTORY_PLANE_WORKSPACE") and os.getenv("FACTORY_PLANE_PROJECT_ID"))
    # New events are appended to this separate outbox by FIESStore only after
    # its immutable event commit. The delivery worker never opens FIES.
    result = {"queued": 0, "gotify_delivered": 0, "plane_delivered": 0}
    if gotify_token and os.getenv("FACTORY_GOTIFY_URL"):
        result["gotify_delivered"] = deliver_gotify(outbox, GotifyClient(os.environ["FACTORY_GOTIFY_URL"], gotify_token))
    if plane_enabled:
        result["plane_delivered"] = deliver_plane(outbox, PlaneClient(
            os.getenv("FACTORY_PLANE_URL", "http://127.0.0.1"), plane_token,
            os.environ["FACTORY_PLANE_WORKSPACE"], os.environ["FACTORY_PLANE_PROJECT_ID"],
        ))
    result.update(outbox.summary())
    return result
