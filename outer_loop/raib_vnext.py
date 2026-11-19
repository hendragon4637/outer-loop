"""Additive RAIB vNext package storage and lexical retrieval.

Preserves the v3 reference_bank tables and hashes. Large files are admitted
only through a separate, bounded package-aware path. No executable asset is run.
Quality starts PENDING; derivatives never become approved exemplars by ingest.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
SHA = re.compile(r"^[0-9a-f]{64}$")
MAX_ARCHIVE = 256 * 1024 * 1024
MAX_MEMBER = 256 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_MEMBERS = 10000
MAX_MATERIALIZE = 512 * 1024 * 1024


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def relative_name(name: str) -> str:
    if not name or "\\" in name or "\0" in name:
        raise ValueError("unsafe package member name")
    path = PurePosixPath(name)
    if (path.is_absolute() or any(p in ("", ".", "..") or p.startswith(".")
                                  for p in path.parts)):
        raise ValueError("unsafe package member name")
    if len(path.parts) > 16 or len(name) > 512:
        raise ValueError("package member path exceeds policy")
    return path.as_posix()


@contextmanager
def _owner_write(directory_fd: int):
    """Temporarily add owner write permission and restore the exact mode."""
    mode = stat.S_IMODE(os.fstat(directory_fd).st_mode)
    if mode & stat.S_IWUSR:
        yield
        return
    os.fchmod(directory_fd, mode | stat.S_IWUSR)
    try:
        yield
    finally:
        os.fchmod(directory_fd, mode)


class RAIBPackages:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve(strict=True)
        if self.root.is_symlink():
            raise ValueError("RAIB root cannot be symlink")
        self.objects = self.root / "objects" / "sha256"
        self.derived = self.root / "derivatives" / "sha256"
        self.materialized = self.root / "materialized-vnext"
        for path in (self.objects, self.derived, self.materialized):
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = self.root / "catalog.sqlite3"
        self.initialize()

    def connect(self):
        db = sqlite3.connect(self.db, timeout=20)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def initialize(self) -> None:
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS package_vnext (
                    package_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL, description TEXT NOT NULL,
                    source_url TEXT NOT NULL, source_revision TEXT NOT NULL,
                    original_archive_sha256 TEXT NOT NULL,
                    license TEXT NOT NULL, rights_json TEXT NOT NULL,
                    manifest_hash TEXT NOT NULL, quality_status TEXT NOT NULL
                      CHECK(quality_status IN ('PENDING','REJECTED','APPROVED')),
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS package_member_vnext (
                    package_id TEXT NOT NULL, relative_path TEXT NOT NULL,
                    sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL,
                    license TEXT NOT NULL, mime_hint TEXT NOT NULL,
                    PRIMARY KEY(package_id,relative_path),
                    FOREIGN KEY(package_id) REFERENCES package_vnext(package_id)
                );
                CREATE INDEX IF NOT EXISTS idx_package_member_digest
                   ON package_member_vnext(sha256);
                CREATE TABLE IF NOT EXISTS derivative_vnext (
                    derivative_id TEXT PRIMARY KEY,
                    package_id TEXT NOT NULL,
                    member_path TEXT NOT NULL,
                    source_sha256 TEXT NOT NULL, output_sha256 TEXT NOT NULL,
                    recipe_sha256 TEXT NOT NULL, renderer TEXT NOT NULL,
                    tool_version TEXT NOT NULL, kind TEXT NOT NULL,
                    quality_status TEXT NOT NULL DEFAULT 'PENDING'
                      CHECK(quality_status IN ('PENDING','REJECTED','APPROVED')),
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(package_id,member_path)
                      REFERENCES package_member_vnext(package_id,relative_path)
                );
                CREATE TABLE IF NOT EXISTS package_quality_history_vnext(
                    decision_id TEXT PRIMARY KEY,
                    package_id TEXT NOT NULL,
                    reviewed_manifest_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reviewer TEXT NOT NULL,
                    approval_ref TEXT NOT NULL,
                    independent INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(package_id) REFERENCES package_vnext(package_id)
                );
                CREATE TABLE IF NOT EXISTS package_retrieval_vnext(
                    event_id TEXT PRIMARY KEY, package_id TEXT NOT NULL,
                    actor TEXT NOT NULL, task_id TEXT NOT NULL,
                    manifest_hash TEXT NOT NULL, created_at TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS package_fts_vnext
                  USING fts5(package_id UNINDEXED,title,description,tags);
                CREATE VIRTUAL TABLE IF NOT EXISTS legacy_fts_vnext
                  USING fts5(reference_id UNINDEXED,title,description,domain,modality,tags);
                CREATE TABLE IF NOT EXISTS vnext_schema_meta (
                  name TEXT PRIMARY KEY, version INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO vnext_schema_meta VALUES('raib-packages',1);
            """)

    def blob_path(self, hash_value: str, *, derivative: bool = False) -> Path:
        if not SHA.fullmatch(hash_value):
            raise ValueError("invalid SHA-256")
        root = self.derived if derivative else self.objects
        return root / hash_value[:2] / hash_value

    def _store_stream(self, source: BinaryIO, max_bytes: int, *,
                      derivative: bool = False) -> tuple[str, int]:
        """Copy bounded bytes, fsync, verify collision and promote atomically."""
        stage = self.root / "processing-vnext"
        stage.mkdir(mode=0o700, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".incoming-", dir=stage)
        h = hashlib.sha256()
        size = 0
        try:
            with os.fdopen(fd, "wb") as output:
                os.fchmod(output.fileno(), 0o400)
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_bytes:
                        raise ValueError("object exceeds ingestion bound")
                    h.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if size == 0:
                raise ValueError("empty asset refused")
            key = h.hexdigest()
            self._link_object(temp, key, size, derivative=derivative)
            return key, size
        finally:
            Path(temp).unlink(missing_ok=True)

    def _link_object(self, temp: str, key: str, size: int, *, derivative: bool) -> None:
        root = self.derived if derivative else self.objects
        # Share the legacy collector's lock so neither writer observes the
        # other's temporary directory permissions as the baseline mode.
        lock_fd = os.open(self.root / ".collector-ingest.lock",
                          os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock_fd, "rb") as lock:
            if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
                raise ValueError("invalid CAS ingest lock")
            fcntl.flock(lock, fcntl.LOCK_EX)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            root_fd = os.open(root, flags)
            try:
                try:
                    shard_fd = os.open(key[:2], flags, dir_fd=root_fd)
                except FileNotFoundError:
                    root_mode = stat.S_IMODE(os.fstat(root_fd).st_mode)
                    with _owner_write(root_fd):
                        os.mkdir(key[:2], root_mode & 0o777, dir_fd=root_fd)
                    shard_fd = os.open(key[:2], flags, dir_fd=root_fd)
                    # Match the directory policy exactly despite process umask.
                    try:
                        os.fchmod(shard_fd, root_mode & 0o777)
                    except BaseException:
                        os.close(shard_fd)
                        raise
                try:
                    try:
                        obj_fd = os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                         dir_fd=shard_fd)
                    except FileNotFoundError:
                        with _owner_write(shard_fd):
                            os.link(temp, key, dst_dir_fd=shard_fd)
                        os.fsync(shard_fd)
                    else:
                        with os.fdopen(obj_fd, "rb") as obj:
                            info = os.fstat(obj.fileno())
                            if (not stat.S_ISREG(info.st_mode) or info.st_size != size
                                    or hashlib.file_digest(obj, "sha256").hexdigest() != key):
                                raise ValueError("existing CAS object integrity failure")
                finally:
                    os.close(shard_fd)
            finally:
                os.close(root_fd)

    def ingest_zip(self, archive: str | Path, *, title: str, description: str,
                   source_url: str, source_revision: str, license: str,
                   rights_confirmed: bool, tags: str = "") -> dict[str, Any]:
        """Ingest an owner-vetted ZIP as an immutable package, not quality approved.

        This path does not change legacy collector limits or discover downloads.
        """
        if not rights_confirmed or not license.strip() or not source_revision.strip():
            raise ValueError("source rights, revision and license required")
        if not source_url or not source_url.startswith(("https://", "owner-upload:")):
            raise ValueError("source identity required")
        path = Path(archive)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARCHIVE:
            raise ValueError("unsafe or oversized ZIP source")
        with path.open("rb") as archive_stream:
            archive_sha, archive_size = self._store_stream(archive_stream, MAX_ARCHIVE)
        if archive_size != path.stat().st_size:
            raise ValueError("archive size changed while ingesting")
        package_id = "pkg-" + sha((source_url + "\0" + source_revision + "\0" +
                                  archive_sha).encode())[:24]
        with self.connect() as db:
            old = db.execute("SELECT * FROM package_vnext WHERE package_id=?",
                             (package_id,)).fetchone()
            if old:
                if old["license"] != license or old["title"] != title or old["source_revision"] != source_revision:
                    raise ValueError("existing package identity conflicts with supplied metadata")
                return self.get(package_id)
        manifest = []
        with zipfile.ZipFile(path) as z:
            infos = [info for info in z.infolist() if not info.is_dir()]
            if not infos or len(infos) > MAX_MEMBERS:
                raise ValueError("ZIP member count outside policy")
            names = set()
            total = 0
            for info in infos:
                name = relative_name(info.filename)
                if name in names:
                    raise ValueError("duplicate archive member")
                names.add(name)
                mode = (info.external_attr >> 16) & 0xFFFF
                if (info.flag_bits & 1) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG)):
                    raise ValueError("encrypted, symlink or special ZIP member")
                if info.file_size < 1 or info.file_size > MAX_MEMBER:
                    raise ValueError("ZIP member size outside policy")
                total += info.file_size
                if total > MAX_EXPANDED:
                    raise ValueError("ZIP expanded bytes over policy")
                if info.compress_size and info.file_size > 200 * max(info.compress_size, 1):
                    raise ValueError("extreme compression ratio refused")
            for info in infos:
                with z.open(info, "r") as stream:
                    file_sha, size = self._store_stream(stream, MAX_MEMBER)
                if size != info.file_size:
                    raise ValueError("ZIP size mismatch")
                manifest.append({"path": relative_name(info.filename), "sha256": file_sha,
                                 "size_bytes": size, "license": license,
                                 "mime_hint": Path(info.filename).suffix.lower()})
        manifest.sort(key=lambda item: item["path"])
        canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        manifest_hash = sha(canonical)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(
                    "INSERT INTO package_vnext VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (package_id, title, description, source_url, source_revision,
                     archive_sha, license,
                     json.dumps({"retain_original": True, "create_previews": True}),
                     manifest_hash, "PENDING", utc_now()))
                db.executemany("INSERT INTO package_member_vnext VALUES(?,?,?,?,?,?)",
                               [(package_id, e["path"], e["sha256"], e["size_bytes"],
                                 e["license"], e["mime_hint"]) for e in manifest])
                db.execute("INSERT INTO package_fts_vnext(package_id,title,description,tags)"
                           " VALUES(?,?,?,?)", (package_id, title, description, tags))
                db.commit()
            except Exception:
                db.rollback()
                raise
        return self.get(package_id)

    def get(self, package_id: str) -> dict[str, Any]:
        if not ID.fullmatch(package_id):
            raise ValueError("invalid package ID")
        with self.connect() as db:
            row = db.execute("SELECT * FROM package_vnext WHERE package_id=?",
                             (package_id,)).fetchone()
            if not row:
                raise KeyError("package not found")
            members = [dict(r) for r in db.execute(
                "SELECT relative_path,sha256,size_bytes,license,mime_hint "
                "FROM package_member_vnext WHERE package_id=? ORDER BY relative_path",
                (package_id,))]
            result = dict(row)
            result["members"] = members
            return result

    def verify(self, package_id: str) -> dict[str, Any]:
        package = self.get(package_id)
        for item in package["members"]:
            file = self.blob_path(item["sha256"])
            if (file.is_symlink() or not file.is_file() or
                    file.stat().st_size != item["size_bytes"] or
                    hashlib.sha256(file.read_bytes()).hexdigest() != item["sha256"]):
                raise ValueError("missing or corrupt package member")
        m = [{"path": e["relative_path"], "sha256": e["sha256"],
              "size_bytes": e["size_bytes"], "license": e["license"],
              "mime_hint": e["mime_hint"]} for e in package["members"]]
        if sha(json.dumps(m, sort_keys=True, separators=(",", ":")).encode()) != package["manifest_hash"]:
            raise ValueError("package manifest mismatch")
        return {"package_id": package_id, "verified": len(m),
                "manifest_hash": package["manifest_hash"]}

    def search(self, query: str, limit: int = 20, *,
               approved_only: bool = False) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("search limit outside policy")
        with self.connect() as db:
            if query.strip():
                # FTS5 accepts expression syntax. Quote terms to avoid syntax errors/injection.
                tokens = re.findall(r"[A-Za-z0-9_-]+", query)[:12]
                if not tokens:
                    return []
                expression = " ".join('"' + t.replace('"', '') + '"' for t in tokens)
                rows = db.execute(
                    "SELECT p.package_id,p.title,p.license,p.quality_status,p.manifest_hash "
                    "FROM package_fts_vnext f JOIN package_vnext p ON p.package_id=f.package_id "
                    "WHERE package_fts_vnext MATCH ? AND (?=0 OR p.quality_status='APPROVED') "
                    "ORDER BY bm25(package_fts_vnext) LIMIT ?",
                    (expression, int(approved_only), limit)).fetchall()
            else:
                rows = db.execute(
                    "SELECT package_id,title,license,quality_status,manifest_hash FROM package_vnext "
                    "WHERE (?=0 OR quality_status='APPROVED') ORDER BY created_at DESC LIMIT ?",
                    (int(approved_only), limit)).fetchall()
        return [dict(row) for row in rows]


    def review_package(self, package_id: str, *, reviewed_manifest_hash: str,
                       decision: str, reviewer: str, approval_ref: str,
                       human_confirmed: bool = False) -> dict[str, Any]:
        """Explicit human review only; this is not an independent model audit."""
        if not human_confirmed or not reviewer.strip() or not approval_ref.strip():
            raise ValueError("human confirmation, reviewer and approval reference required")
        if decision not in {"APPROVE", "REJECT"}:
            raise ValueError("unsupported quality decision")
        package = self.get(package_id)
        if reviewed_manifest_hash != package["manifest_hash"]:
            raise ValueError("reviewed manifest hash mismatch")
        # Refuse to approve corrupt data even after human review.
        self.verify(package_id)
        status = "APPROVED" if decision == "APPROVE" else "REJECTED"
        key = "pq-" + sha((package_id + "\0" + reviewed_manifest_hash +
                          "\0" + decision + "\0" + reviewer +
                          "\0" + approval_ref).encode())[:24]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                previous = db.execute("SELECT * FROM package_quality_history_vnext "
                                      "WHERE package_id=? ORDER BY created_at DESC LIMIT 1",
                                      (package_id,)).fetchone()
                if previous and previous["decision_id"] != key:
                    raise ValueError("changing a reviewed decision requires a separate correction workflow")
                db.execute("INSERT OR IGNORE INTO package_quality_history_vnext "
                           "VALUES(?,?,?,?,?,?,?,?)",
                           (key, package_id, reviewed_manifest_hash, status,
                            reviewer, approval_ref, 0, utc_now()))
                db.execute("UPDATE package_vnext SET quality_status=? WHERE package_id=?",
                           (status, package_id))
                db.commit()
            except Exception:
                db.rollback()
                raise
        return {"package_id": package_id, "quality_status": status,
                "decision_id": key, "independent": False}


    def reindex_legacy(self) -> dict[str, int]:
        """Rebuild lexical metadata search from v3, never update v3 source rows."""
        with self.connect() as db:
            table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                               "AND name='reference_artifact'").fetchone()
            if not table:
                return {"legacy_rows": 0}
            rows = db.execute(
                "SELECT r.reference_id,r.title,r.description,r.domain,r.modality,"
                "COALESCE(f.tags_json,'[]') AS tags "
                "FROM reference_artifact r LEFT JOIN reference_facets f "
                "ON r.reference_id=f.reference_id").fetchall()
            db.execute("DELETE FROM legacy_fts_vnext")
            db.executemany("INSERT INTO legacy_fts_vnext("
                           "reference_id,title,description,domain,modality,tags)"
                           " VALUES(?,?,?,?,?,?)",
                           [tuple(row) for row in rows])
        return {"legacy_rows": len(rows)}

    def search_legacy(self, query: str, limit: int = 20,
                      *, approved_only: bool = False) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100:
            raise ValueError("search limit outside policy")
        tokens = re.findall(r"[A-Za-z0-9_-]+", query)[:12]
        if not tokens:
            return []
        expression = " ".join('"' + term + '"' for term in tokens)
        with self.connect() as db:
            rows = db.execute(
                "SELECT r.reference_id,r.title,r.license,r.review_status,"
                "r.access_tier,r.sha256 FROM legacy_fts_vnext f "
                "JOIN reference_artifact r ON r.reference_id=f.reference_id "
                "WHERE legacy_fts_vnext MATCH ? AND r.access_tier != 'evaluator_only' "
                "AND (?=0 OR r.review_status='APPROVED') "
                "ORDER BY bm25(legacy_fts_vnext) LIMIT ?",
                (expression, int(approved_only), limit)).fetchall()
        return [{"record_type": "legacy_reference", **dict(row)} for row in rows]

    def materialize(self, package_id: str, task_id: str, *,
                    actor: str = "worker", max_bytes: int = MAX_MATERIALIZE) -> dict[str, Any]:
        if not ID.fullmatch(task_id) or not ID.fullmatch(actor):
            raise ValueError("invalid materialization identity")
        package = self.get(package_id)
        if sum(m["size_bytes"] for m in package["members"]) > max_bytes:
            raise ValueError("materialization budget exceeded")
        self.verify(package_id)
        destination = self.materialized / task_id / package_id
        destination.mkdir(mode=0o700, parents=True, exist_ok=True)
        files = []
        for item in package["members"]:
            relative = relative_name(item["relative_path"])
            path = destination.joinpath(*PurePosixPath(relative).parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            src = self.blob_path(item["sha256"])
            if path.exists():
                if (path.is_symlink() or
                        hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]):
                    raise ValueError("materialized file conflict")
            else:
                shutil.copyfile(src, path)
                path.chmod(0o444)
            files.append(str(path))
        receipt = {"package_id": package_id, "task_id": task_id, "actor": actor,
                   "manifest_hash": package["manifest_hash"], "paths": files}
        with self.connect() as db:
            key = "retr-" + sha((package_id + "\0" + task_id + "\0" + actor).encode())[:24]
            db.execute("INSERT OR IGNORE INTO package_retrieval_vnext VALUES(?,?,?,?,?,?)",
                       (key, package_id, actor, task_id,
                        package["manifest_hash"], utc_now()))
        return receipt

    def register_derivative(self, package_id: str, member_path: str,
                            output: str | Path, recipe: dict, *, renderer: str,
                            tool_version: str, kind: str) -> dict[str, Any]:
        """Register a real generated file as unreviewed; NEVER auto-promote."""
        source = next((m for m in self.get(package_id)["members"]
                       if m["relative_path"] == relative_name(member_path)), None)
        if not source:
            raise ValueError("source member not found")
        output = Path(output)
        if output.is_symlink() or not output.is_file():
            raise ValueError("invalid derivative")
        recipe_sha = sha(json.dumps(recipe, sort_keys=True, separators=(",", ":")).encode())
        with output.open("rb") as stream:
            output_sha, _ = self._store_stream(stream, MAX_MEMBER, derivative=True)
        derivative_id = "drv-" + sha((source["sha256"] + output_sha + recipe_sha +
                                      renderer + tool_version).encode())[:24]
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO derivative_vnext VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (derivative_id, package_id, source["relative_path"], source["sha256"],
                 output_sha, recipe_sha, renderer, tool_version, kind, "PENDING", utc_now()))
        return {"derivative_id": derivative_id, "sha256": output_sha,
                "recipe_sha256": recipe_sha, "quality_status": "PENDING"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default="/opt/aipc/meta-outer-loop-system/outer-loop-home/reference_bank")
    sub = ap.add_subparsers(dest="action", required=True)
    p = sub.add_parser("ingest-zip")
    for field in ("archive", "title", "source-url", "source-revision", "license"):
        p.add_argument("--" + field, required=True)
    p.add_argument("--description", default="")
    p.add_argument("--tags", default="")
    p.add_argument("--rights-confirmed", action="store_true")
    sub.add_parser("reindex-legacy")
    q = sub.add_parser("search")
    q.add_argument("query", nargs="?", default="")
    q.add_argument("--approved-only", action="store_true")
    q.add_argument("--include-legacy", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("package_id")
    review = sub.add_parser("review")
    review.add_argument("package_id")
    review.add_argument("--reviewed-manifest-hash", required=True)
    review.add_argument("--decision", choices=["APPROVE", "REJECT"], required=True)
    review.add_argument("--reviewer", required=True)
    review.add_argument("--approval-ref", required=True)
    review.add_argument("--human-confirmed", action="store_true")
    m = sub.add_parser("materialize")
    m.add_argument("package_id")
    m.add_argument("task_id")
    args = ap.parse_args(argv)
    bank = RAIBPackages(args.root)
    if args.action == "ingest-zip":
        result = bank.ingest_zip(args.archive, title=args.title,
            description=args.description, source_url=args.source_url,
            source_revision=args.source_revision, license=args.license,
            rights_confirmed=args.rights_confirmed, tags=args.tags)
    elif args.action == "reindex-legacy":
        result = bank.reindex_legacy()
    elif args.action == "search":
        result = bank.search(args.query, approved_only=args.approved_only)
        if args.include_legacy:
            result.extend(bank.search_legacy(args.query, approved_only=args.approved_only))
    elif args.action == "verify":
        result = bank.verify(args.package_id)
    elif args.action == "review":
        result = bank.review_package(
            args.package_id, reviewed_manifest_hash=args.reviewed_manifest_hash,
            decision=args.decision, reviewer=args.reviewer,
            approval_ref=args.approval_ref,
            human_confirmed=args.human_confirmed)
    else:
        result = bank.materialize(args.package_id, args.task_id)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
