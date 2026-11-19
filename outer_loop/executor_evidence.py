"""Private, per-run executor evidence. Never writes into curated RAIB.

Files are content-hashed under a per-run root. Publication is a separate
idempotent operation; a self-reported PASS is never a RAIB quality approval.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
_THREAD = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,127}$")
MAX_FILE = 128 * 1024 * 1024
MAX_ATTACHMENTS = 20
ALLOWED_SUFFIX = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4",
                  ".webm", ".md", ".txt", ".json", ".jsonl", ".pdf", ".csv"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def atomic_json(path: Path, document: dict[str, Any]) -> None:
    """Atomic metadata update, private by default."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(document, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()
    fd, tmp = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _safe_relative(value: str) -> PurePosixPath:
    if not value or "\\" in value:
        raise ValueError("unsafe evidence path")
    relative = PurePosixPath(value)
    if (relative.is_absolute() or not relative.parts or
            any(part in (".", "..") or part.startswith(".") for part in relative.parts)):
        raise ValueError("unsafe evidence path")
    return relative


class EvidenceRun:
    """Separate, private evidence store. No RAIB imports or writes."""

    def __init__(self, base_dir: str | Path, project_id: str, run_id: str):
        if not _ID.fullmatch(project_id) or not _ID.fullmatch(run_id):
            raise ValueError("invalid project/run ID")
        base = Path(base_dir).expanduser().resolve(strict=True)
        self.root = base / "executor-evidence" / project_id / run_id
        if self.root.exists() and self.root.is_symlink():
            raise ValueError("run root cannot be a symlink")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root.chmod(0o700)
        self.manifest_path = self.root / "manifest.json"
        self.publication_path = self.root / "publication.json"
        if not self.manifest_path.exists():
            atomic_json(self.manifest_path, {
                "schema_version": "executor-evidence.v1",
                "project_id": project_id,
                "run_id": run_id,
                "created_at": now(),
                "status": "RUNNING",
                "independent_reviewed": False,
                "raib_promoted": False,
                "entries": [],
            })

    def manifest(self) -> dict[str, Any]:
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def record_bytes(self, relative: str, data: bytes, kind: str,
                     *, original: bool = True, source_ref: str = "") -> dict[str, Any]:
        path = _safe_relative(relative)
        if len(data) > MAX_FILE:
            raise ValueError("evidence file over limit")
        if path.suffix.lower() not in ALLOWED_SUFFIX:
            raise ValueError("unsupported evidence file type")
        target = self.root.joinpath(*path.parts)
        for parent in [self.root, *list(target.parents)[:-1]]:
            if parent.exists() and parent.is_symlink():
                raise ValueError("symlink parent refused")
        target.parent.mkdir(parents=True, exist_ok=True)
        hash_value = digest(data)
        if target.exists():
            if not target.is_file() or target.is_symlink() or digest(target.read_bytes()) != hash_value:
                raise ValueError("existing evidence has different content")
        else:
            fd, temp = tempfile.mkstemp(prefix=".evidence-", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    os.fchmod(stream.fileno(), 0o400)
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, target)
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
        doc = self.manifest()
        entry = {"path": relative, "sha256": hash_value, "size_bytes": len(data),
                 "kind": kind, "original": bool(original), "source_ref": source_ref}
        existing = [e for e in doc["entries"] if e["path"] == relative]
        if existing and existing[0] != entry:
            raise ValueError("evidence entry conflict")
        if not existing:
            doc["entries"].append(entry)
            atomic_json(self.manifest_path, doc)
        return entry

    def record_file(self, path: Path, relative: str, kind: str, *,
                    allowed_root: str | Path, original: bool = True,
                    source_ref: str = "") -> dict[str, Any]:
        root = Path(allowed_root).resolve(strict=True)
        src = Path(path)
        if src.is_symlink():
            raise ValueError("symlink source refused")
        resolved = src.resolve(strict=True)
        resolved.relative_to(root)
        if not resolved.is_file() or resolved.stat().st_size > MAX_FILE:
            raise ValueError("unsupported evidence source")
        return self.record_bytes(relative, resolved.read_bytes(), kind,
                                 original=original, source_ref=source_ref)

    def verify(self) -> dict[str, Any]:
        doc = self.manifest()
        for entry in doc["entries"]:
            path = _safe_relative(entry["path"])
            target = self.root.joinpath(*path.parts)
            if target.is_symlink() or not target.is_file():
                raise ValueError("missing or symlink evidence")
            if (target.stat().st_size != entry["size_bytes"] or
                    digest(target.read_bytes()) != entry["sha256"]):
                raise ValueError("evidence checksum mismatch")
        return {"verified": len(doc["entries"]), "manifest_sha256": digest(self.manifest_path.read_bytes())}

    def set_status(self, status: str) -> dict[str, Any]:
        if status not in {"RUNNING", "SELF_EVALUATED_PASS", "INCOMPLETE", "BLOCKED", "FAILED"}:
            raise ValueError("invalid evidence status")
        doc = self.manifest()
        doc["status"] = status
        atomic_json(self.manifest_path, doc)
        return doc

    def publish(self, thread_id: str, *, cli: str = "/home/aipc/.local/bin/plannotator",
                session: str = "outer-loop-executor") -> dict[str, Any]:
        """Publish once, then read the thread back. Safe to retry after a timeout.

        This validates message delivery but makes no independent quality claim.
        """
        if not _THREAD.fullmatch(thread_id):
            raise ValueError("invalid thread ID")
        checked = self.verify()
        doc = self.manifest()
        current = json.loads(self.publication_path.read_text()) if self.publication_path.exists() else {}
        if current.get("status") in {"MESSAGE_READ_BACK", "GUI_VERIFIED"}:
            return current
        key = "executor-final-" + digest((doc["project_id"] + ":" + doc["run_id"] +
                                         ":" + checked["manifest_sha256"]).encode())
        attachments = [str(self.root / e["path"]) for e in doc["entries"]
                       if e["path"].startswith("artifacts/")
                       and Path(e["path"]).suffix.lower() in ALLOWED_SUFFIX]
        # Always include the manifest, even for a failure with no media.
        attachments = [str(self.manifest_path)] + attachments[:MAX_ATTACHMENTS - 1]
        text = (f"## Executor result: {doc['status']}\n\n"
                f"Project: \`{doc['project_id']}\` · Run: \`{doc['run_id']}\`\n\n"
                f"Verified evidence files: **{checked['verified']}**.\n\n"
                f"Manifest SHA-256: \`{checked['manifest_sha256']}\`.\n\n"
                "This is executor-produced evidence, **not independent review or RAIB promotion**.")
        pending = {"status": "PUBLISH_PENDING", "thread_id": thread_id,
                   "idempotency_key": key, "manifest_sha256": checked["manifest_sha256"]}
        atomic_json(self.publication_path, pending)
        payload = {"reply_to": thread_id, "body": text,
                   "attachments": attachments, "idempotency_key": key}
        response = _plannotator(cli, session, "send_message", payload)
        message_id = response.get("message_id")
        if not message_id:
            raise ValueError("Plannotator did not confirm a message ID")
        pending.update(message_id=message_id, status="SENT")
        atomic_json(self.publication_path, pending)
        thread = _plannotator(cli, session, "read_thread",
                             {"thread_id": thread_id, "limit": 100, "format": "full"})
        messages = (thread.get("thread") or thread).get("messages", [])
        posted = next((m for m in messages if m.get("id") == message_id), None)
        if posted is None:
            raise ValueError("published message not found during read-back")
        # This only verifies delivery. Attachment opening/rendering needs GUI verification.
        pending.update(status="MESSAGE_READ_BACK", verified_at=now(),
                       attachment_rendering="NOT_YET_GUI_VERIFIED")
        atomic_json(self.publication_path, pending)
        return pending


def _plannotator(cli: str, session: str, action: str, payload: dict) -> dict:
    process = subprocess.run(
        [cli, "inbox", "call", "--session", session, action, "-"],
        input=json.dumps(payload), text=True, capture_output=True,
        timeout=65, check=False,
        env={"HOME": str(Path.home()), "PATH": "/usr/local/bin:/usr/bin:/bin"},
    )
    if process.returncode:
        raise RuntimeError("Plannotator " + action + " failed: " + process.stderr[:200])
    return json.loads(process.stdout)
