"""Rights-aware, content-addressed multimodal reference bank (staging v1).

Canonical bytes live in an immutable SHA-256 object store. SQLite is a
rebuildable catalog; access is re-evaluated for every retrieval. This module
never executes ingested content and never treats embedded text as instructions.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
TIERS = {"discoverable", "reviewable", "worker_original", "evaluator_only"}
REVIEW = {"PENDING", "APPROVED", "REJECTED"}
MAX_OBJECT_BYTES = 64 * 1024 * 1024
MAX_PREVIEW_BYTES = 4 * 1024 * 1024


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class ReferenceBankError(ValueError):
    pass


class AccessDenied(ReferenceBankError):
    pass


class IntegrityError(ReferenceBankError):
    pass


class ReferenceBank:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.objects = self.root / "objects" / "sha256"
        self.previews = self.root / "previews"
        self.materialized = self.root / "materialized"
        self.reps = self.root / "REP"
        for p in (self.objects, self.previews, self.materialized, self.reps):
            p.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "catalog.sqlite3"
        self._init_db()

    def _connect(self):
        c = sqlite3.connect(self.db, timeout=20)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def _init_db(self):
        with self._connect() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS reference_artifact(
              reference_id TEXT PRIMARY KEY, family_id TEXT NOT NULL, title TEXT NOT NULL,
              description TEXT NOT NULL, domain TEXT NOT NULL, modality TEXT NOT NULL,
              license TEXT NOT NULL, access_tier TEXT NOT NULL, sha256 TEXT NOT NULL,
              size_bytes INTEGER NOT NULL, mime_type TEXT NOT NULL, object_uri TEXT NOT NULL,
              source_url TEXT NOT NULL, source_revision TEXT NOT NULL, publisher TEXT NOT NULL,
              rights_json TEXT NOT NULL, ingest_state TEXT NOT NULL, extraction_status TEXT NOT NULL,
              review_status TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(reference_id, sha256));
            CREATE INDEX IF NOT EXISTS idx_ref_sha ON reference_artifact(sha256);
            CREATE INDEX IF NOT EXISTS idx_ref_facets ON reference_artifact(domain, modality, license);
            CREATE TABLE IF NOT EXISTS representation(
              representation_id TEXT PRIMARY KEY, reference_id TEXT NOT NULL,
              kind TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL,
              mime_type TEXT NOT NULL, path TEXT NOT NULL, derives_from TEXT NOT NULL,
              tool TEXT NOT NULL, created_at TEXT NOT NULL,
              FOREIGN KEY(reference_id) REFERENCES reference_artifact(reference_id));
            CREATE TABLE IF NOT EXISTS relationship(
              source_id TEXT NOT NULL, relation TEXT NOT NULL, target_id TEXT NOT NULL,
              evidence TEXT NOT NULL, PRIMARY KEY(source_id, relation, target_id));
            CREATE TABLE IF NOT EXISTS retrieval_audit(
              audit_id TEXT PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL,
              reference_id TEXT, representation_id TEXT, success INTEGER NOT NULL,
              detail TEXT NOT NULL, occurred_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS evidence_bundle(
              bundle_id TEXT PRIMARY KEY, reference_ids_json TEXT NOT NULL,
              manifest_sha256 TEXT NOT NULL, path TEXT NOT NULL, review_status TEXT NOT NULL,
              plannotator_thread_id TEXT, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reference_facets(
              reference_id TEXT PRIMARY KEY, subdomain TEXT NOT NULL DEFAULT '',
              artifact_type TEXT NOT NULL DEFAULT '', native_tool TEXT NOT NULL DEFAULT '',
              right_scope TEXT NOT NULL DEFAULT '', validation_status TEXT NOT NULL DEFAULT '',
              quality_evidence TEXT NOT NULL DEFAULT '', provenance_depth INTEGER NOT NULL DEFAULT 0,
              supported_platform TEXT NOT NULL DEFAULT '', language TEXT NOT NULL DEFAULT '',
              format TEXT NOT NULL DEFAULT '', tags_json TEXT NOT NULL DEFAULT '[]',
              original_kind TEXT NOT NULL DEFAULT 'full-original', extraction_ready INTEGER NOT NULL DEFAULT 0,
              FOREIGN KEY(reference_id) REFERENCES reference_artifact(reference_id));
            CREATE TABLE IF NOT EXISTS schema_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT OR IGNORE INTO schema_meta VALUES('schema_version','2');
            UPDATE schema_meta SET value='2' WHERE key='schema_version';
            """)

    def _object_path(self, digest: str) -> Path:
        if not SHA_RE.fullmatch(digest):
            raise ReferenceBankError("invalid digest")
        return self.objects / digest[:2] / digest

    def _audit(self, actor, action, ref, rep, ok, detail):
        with self._connect() as c:
            c.execute(
                "INSERT INTO retrieval_audit VALUES(?,?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    actor,
                    action,
                    ref,
                    rep,
                    int(ok),
                    detail[:500],
                    utc_now(),
                ),
            )

    @staticmethod
    def inspect_zip(
        path: str | Path, *, max_members=1000, max_expanded=64 * 1024 * 1024
    ):
        total = 0
        with zipfile.ZipFile(path) as z:
            if len(z.infolist()) > max_members:
                raise ReferenceBankError("archive member limit exceeded")
            for i in z.infolist():
                p = PurePosixPath(i.filename)
                if p.is_absolute() or ".." in p.parts or "\\" in i.filename:
                    raise ReferenceBankError("unsafe archive path")
                mode = i.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ReferenceBankError("archive symlink refused")
                total += i.file_size
                if total > max_expanded:
                    raise ReferenceBankError("archive expansion limit exceeded")
        return {
            "members": len(zipfile.ZipFile(path).infolist()),
            "expanded_bytes": total,
        }

    def ingest(
        self, source_path: str | Path, manifest: dict[str, Any]
    ) -> dict[str, Any]:
        p = Path(source_path).resolve(strict=True)
        if not p.is_file() or p.is_symlink():
            raise ReferenceBankError("source must be a regular non-symlink file")
        size = p.stat().st_size
        if size < 1 or size > MAX_OBJECT_BYTES:
            raise ReferenceBankError("source size outside policy")
        required = {
            "reference_id",
            "family_id",
            "title",
            "description",
            "domain",
            "modality",
            "license",
            "access_tier",
            "source_url",
            "source_revision",
            "publisher",
            "rights",
        }
        missing = sorted(required - manifest.keys())
        if missing:
            raise ReferenceBankError("missing manifest fields: " + ",".join(missing))
        rid = manifest["reference_id"]
        if not isinstance(rid, str) or not ID_RE.fullmatch(rid):
            raise ReferenceBankError("invalid reference_id")
        if manifest["access_tier"] not in TIERS:
            raise ReferenceBankError("invalid access tier")
        rights = manifest["rights"]
        if not isinstance(rights, dict) or not all(
            rights.get(k) is True for k in ("retain_original", "create_previews")
        ):
            raise ReferenceBankError(
                "rights do not permit original retention and previews"
            )
        h = hashlib.sha256()
        with p.open("rb") as f:
            while chunk := f.read(1024 * 1024):
                h.update(chunk)
        digest = h.hexdigest()
        expected = manifest.get("expected_sha256")
        if expected and expected != digest:
            raise IntegrityError("source digest does not match expected_sha256")
        target = self._object_path(digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise IntegrityError("existing canonical object is corrupt")
        else:
            fd, tmp = tempfile.mkstemp(prefix=".ingest-", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as out, p.open("rb") as src:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                    out.flush()
                    os.fsync(out.fileno())
                os.chmod(tmp, 0o400)
                os.replace(tmp, target)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        mime = (
            manifest.get("mime_type")
            or mimetypes.guess_type(p.name)[0]
            or "application/octet-stream"
        )
        row = (
            rid,
            manifest["family_id"],
            manifest["title"],
            manifest["description"],
            manifest["domain"],
            manifest["modality"],
            manifest["license"],
            manifest["access_tier"],
            digest,
            size,
            mime,
            f"object://sha256/{digest}",
            manifest["source_url"],
            manifest["source_revision"],
            manifest["publisher"],
            _json(rights),
            "ACCEPTED",
            "NOT_RUN",
            "PENDING",
            utc_now(),
        )
        with self._connect() as c:
            existing = c.execute(
                "SELECT sha256 FROM reference_artifact WHERE reference_id=?", (rid,)
            ).fetchone()
            if existing and existing[0] != digest:
                raise ReferenceBankError("reference_id already pins different bytes")
            c.execute(
                "INSERT OR IGNORE INTO reference_artifact VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                row,
            )
        return self.get(
            rid,
            actor="evaluator"
            if manifest["access_tier"] == "evaluator_only"
            else "ingest",
            include_paths=True,
        )

    def add_preview(
        self,
        reference_id: str,
        source_path: str | Path,
        *,
        kind="preview",
        tool="source-copy",
    ):
        ref = self._row(reference_id)
        p = Path(source_path).resolve(strict=True)
        if not p.is_file() or p.is_symlink() or p.stat().st_size > MAX_PREVIEW_BYTES:
            raise ReferenceBankError("invalid preview")
        data = p.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        suffix = p.suffix.lower()[:12]
        dest = self.previews / reference_id / f"{kind}-{digest[:16]}{suffix}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            dest.write_bytes(data)
            dest.chmod(0o444)
        repid = f"rep-{digest[:24]}"
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        with self._connect() as c:
            c.execute(
                "INSERT OR IGNORE INTO representation VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    repid,
                    reference_id,
                    kind,
                    digest,
                    len(data),
                    mime,
                    str(dest),
                    ref["sha256"],
                    tool,
                    utc_now(),
                ),
            )
        return {
            "representation_id": repid,
            "sha256": digest,
            "size_bytes": len(data),
            "mime_type": mime,
            "path": str(dest),
        }

    def set_facets(self, reference_id: str, facets: dict[str, Any]):
        self._row(reference_id)
        keys = (
            "subdomain",
            "artifact_type",
            "native_tool",
            "right_scope",
            "validation_status",
            "quality_evidence",
            "provenance_depth",
            "supported_platform",
            "language",
            "format",
            "tags",
            "original_kind",
            "extraction_ready",
        )
        unknown = sorted(set(facets) - set(keys))
        if unknown:
            raise ReferenceBankError("unknown facets: " + ",".join(unknown))
        values = {key: facets.get(key, "") for key in keys}
        values["provenance_depth"] = int(values["provenance_depth"] or 0)
        values["extraction_ready"] = int(bool(values["extraction_ready"]))
        tags = values.pop("tags") or []
        if not isinstance(tags, list) or not all(
            isinstance(x, str) and len(x) <= 80 for x in tags
        ):
            raise ReferenceBankError("tags must be a bounded string list")
        with self._connect() as c:
            c.execute(
                """INSERT INTO reference_facets VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              ON CONFLICT(reference_id) DO UPDATE SET
              subdomain=excluded.subdomain, artifact_type=excluded.artifact_type, native_tool=excluded.native_tool,
              right_scope=excluded.right_scope, validation_status=excluded.validation_status,
              quality_evidence=excluded.quality_evidence, provenance_depth=excluded.provenance_depth,
              supported_platform=excluded.supported_platform, language=excluded.language, format=excluded.format,
              tags_json=excluded.tags_json, original_kind=excluded.original_kind, extraction_ready=excluded.extraction_ready""",
                (
                    reference_id,
                    values["subdomain"],
                    values["artifact_type"],
                    values["native_tool"],
                    values["right_scope"],
                    values["validation_status"],
                    values["quality_evidence"],
                    values["provenance_depth"],
                    values["supported_platform"],
                    values["language"],
                    values["format"],
                    _json(tags),
                    values["original_kind"],
                    values["extraction_ready"],
                ),
            )
        return self.get(
            reference_id,
            actor="evaluator"
            if self._row(reference_id)["access_tier"] == "evaluator_only"
            else "principal",
        )

    def _row(self, rid):
        with self._connect() as c:
            r = c.execute(
                "SELECT * FROM reference_artifact WHERE reference_id=?", (rid,)
            ).fetchone()
        if not r:
            raise KeyError(rid)
        return dict(r)

    @staticmethod
    def _allowed(row, actor, original=False):
        tier = row["access_tier"]
        if tier == "evaluator_only" and actor != "evaluator":
            return False
        if original:
            if tier not in {"worker_original", "evaluator_only"}:
                return False
            if actor not in {"worker", "evaluator"}:
                return False
        return True

    def get(self, reference_id, *, actor="principal", include_paths=False):
        r = self._row(reference_id)
        if not self._allowed(r, actor):
            self._audit(actor, "get", reference_id, None, False, "tier denied")
            raise AccessDenied("reference denied")
        r["rights"] = json.loads(r.pop("rights_json"))
        if not include_paths:
            r.pop("object_uri", None)
        with self._connect() as c:
            reps = [
                dict(x)
                for x in c.execute(
                    "SELECT representation_id,kind,sha256,size_bytes,mime_type FROM representation WHERE reference_id=? ORDER BY kind",
                    (reference_id,),
                )
            ]
        r["representations"] = reps
        with self._connect() as c:
            facet = c.execute(
                "SELECT * FROM reference_facets WHERE reference_id=?", (reference_id,)
            ).fetchone()
        r["facets"] = dict(facet) if facet else {}
        if r["facets"]:
            r["facets"]["tags"] = json.loads(r["facets"].pop("tags_json"))
        self._audit(actor, "get", reference_id, None, True, "ok")
        return r

    def search(
        self,
        query="",
        *,
        actor="principal",
        domain=None,
        modality=None,
        license=None,
        max_results=20,
        facets: dict[str, Any] | None = None,
    ):
        if not 1 <= max_results <= 100:
            raise ReferenceBankError("max_results outside policy")
        terms = []
        args = []
        if query:
            terms.append(
                "(lower(title) LIKE ? OR lower(description) LIKE ? OR lower(reference_id) LIKE ?)"
            )
            q = f"%{query.lower()}%"
            args += [q, q, q]
        for col, val in (
            ("domain", domain),
            ("modality", modality),
            ("license", license),
        ):
            if val is not None:
                terms.append(f"{col}=?")
                args.append(val)
        if actor != "evaluator":
            terms.append("access_tier!='evaluator_only'")
        sql = "SELECT reference_id,title,domain,modality,license,access_tier,sha256,size_bytes,review_status,extraction_status FROM reference_artifact"
        if terms:
            sql += " WHERE " + " AND ".join(terms)
        sql += " ORDER BY reference_id LIMIT ?"
        args.append(1000 if facets else max_results)
        with self._connect() as c:
            rows = [dict(x) for x in c.execute(sql, args)]
        if facets:
            allowed = {
                "subdomain",
                "artifact_type",
                "native_tool",
                "right_scope",
                "validation_status",
                "quality_evidence",
                "supported_platform",
                "language",
                "format",
                "original_kind",
                "extraction_ready",
            }
            unknown = sorted(set(facets) - allowed)
            if unknown:
                raise ReferenceBankError("unknown search facets: " + ",".join(unknown))
            filtered = []
            with self._connect() as c:
                for item in rows:
                    f = c.execute(
                        "SELECT * FROM reference_facets WHERE reference_id=?",
                        (item["reference_id"],),
                    ).fetchone()
                    record = dict(f) if f else {}
                    if all(str(record.get(k, "")) == str(v) for k, v in facets.items()):
                        filtered.append(item)
            rows = filtered[:max_results]
        for x in rows:
            with self._connect() as c:
                x["preview_available"] = bool(
                    c.execute(
                        "SELECT 1 FROM representation WHERE reference_id=?",
                        (x["reference_id"],),
                    ).fetchone()
                )
            x["original_available"] = self._allowed(
                self._row(x["reference_id"]), actor, original=True
            )
        self._audit(actor, "search", None, None, True, f"results={len(rows)}")
        return rows

    def preview(
        self,
        reference_id,
        representation_id,
        *,
        actor="principal",
        max_bytes=MAX_PREVIEW_BYTES,
    ):
        ref = self._row(reference_id)
        if not self._allowed(ref, actor):
            raise AccessDenied("reference denied")
        with self._connect() as c:
            row = c.execute(
                "SELECT * FROM representation WHERE reference_id=? AND representation_id=?",
                (reference_id, representation_id),
            ).fetchone()
        if not row:
            raise KeyError(representation_id)
        p = Path(row["path"]).resolve()
        p.relative_to(self.previews.resolve())
        data = p.read_bytes()
        if len(data) > max_bytes or hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise IntegrityError("preview integrity failure")
        self._audit(
            actor, "preview", reference_id, representation_id, True, "bytes returned"
        )
        return {
            "reference_id": reference_id,
            "representation_id": representation_id,
            "mime_type": row["mime_type"],
            "sha256": row["sha256"],
            "size_bytes": len(data),
            "content_base64": base64.b64encode(data).decode(),
        }

    def materialize(
        self, reference_id, worker_task_id, *, actor="worker", ttl_seconds=3600
    ):
        if not ID_RE.fullmatch(worker_task_id) or not 60 <= ttl_seconds <= 86400:
            raise ReferenceBankError("invalid task or TTL")
        r = self._row(reference_id)
        if not self._allowed(r, actor, original=True):
            self._audit(
                actor, "materialize", reference_id, None, False, "original denied"
            )
            raise AccessDenied("original denied")
        src = self._object_path(r["sha256"])
        if hashlib.sha256(src.read_bytes()).hexdigest() != r["sha256"]:
            raise IntegrityError("canonical object corrupt")
        destdir = (self.materialized / worker_task_id).resolve()
        destdir.relative_to(self.materialized.resolve())
        destdir.mkdir(parents=True, exist_ok=True)
        destdir.chmod(0o755)
        dest = destdir / f"{reference_id}-{r['sha256'][:12]}"
        if dest.exists():
            if hashlib.sha256(dest.read_bytes()).hexdigest() != r["sha256"]:
                raise IntegrityError("existing materialization corrupt")
        else:
            shutil.copyfile(src, dest)
        dest.chmod(0o444)
        meta = {
            "reference_id": reference_id,
            "sha256": r["sha256"],
            "path": str(dest),
            "read_only": True,
            "expires_at_epoch": int(time.time()) + ttl_seconds,
        }
        lease = destdir / ".lease.json"
        if lease.exists():
            lease.chmod(0o600)
        lease.write_text(_json(meta) + "\n")
        lease.chmod(0o444)
        destdir.chmod(0o555)
        self._audit(
            actor, "materialize", reference_id, None, True, f"task={worker_task_id}"
        )
        return meta

    def cleanup_expired(self, now=None):
        now = int(now or time.time())
        removed = []
        for d in self.materialized.iterdir():
            if not d.is_dir():
                continue
            lease = d / ".lease.json"
            try:
                expires = int(json.loads(lease.read_text())["expires_at_epoch"])
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                continue
            if expires <= now:
                d.chmod(0o755)
                shutil.rmtree(d)
                removed.append(d.name)
        return removed

    def related(self, reference_id, *, actor="principal"):
        self.get(reference_id, actor=actor)
        with self._connect() as c:
            rows = c.execute(
                "SELECT relation,target_id,evidence FROM relationship WHERE source_id=? ORDER BY relation,target_id",
                (reference_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def review_history(self, reference_id, *, actor="principal"):
        self.get(reference_id, actor=actor)
        with self._connect() as c:
            rows = c.execute(
                "SELECT * FROM evidence_bundle WHERE reference_ids_json LIKE ? ORDER BY created_at",
                (f'%"{reference_id}"%',),
            ).fetchall()
        return [dict(row) for row in rows]

    def link_pending_review(self, bundle_id, plannotator_thread_id):
        if not ID_RE.fullmatch(bundle_id) or not ID_RE.fullmatch(plannotator_thread_id):
            raise ReferenceBankError("invalid review link")
        with self._connect() as c:
            row = c.execute(
                "SELECT review_status FROM evidence_bundle WHERE bundle_id=?",
                (bundle_id,),
            ).fetchone()
            if not row or row[0] != "PENDING":
                raise ReferenceBankError("only existing PENDING bundles can be linked")
            c.execute(
                "UPDATE evidence_bundle SET plannotator_thread_id=? WHERE bundle_id=?",
                (plannotator_thread_id, bundle_id),
            )
        return {
            "bundle_id": bundle_id,
            "plannotator_thread_id": plannotator_thread_id,
            "review_status": "PENDING",
        }

    def bundle(self, reference_ids, *, actor="principal", plannotator_thread_id=None):
        if not reference_ids:
            raise ReferenceBankError("bundle requires references")
        refs = [self.get(x, actor=actor) for x in reference_ids]
        bid = (
            "REP-"
            + hashlib.sha256(
                _json([(x["reference_id"], x["sha256"]) for x in refs]).encode()
            )
            .hexdigest()[:16]
            .upper()
        )
        d = self.reps / bid
        d.mkdir(parents=True, exist_ok=True)
        existing_manifest = d / "manifest.json"
        if existing_manifest.exists():
            payload = existing_manifest.read_bytes()
            digest = hashlib.sha256(payload).hexdigest()
            return {
                "bundle_id": bid,
                "manifest_sha256": digest,
                "path": str(d),
                "review_status": "PENDING",
            }
        manifest = {
            "schema_version": "raib-rep-v1",
            "bundle_id": bid,
            "references": refs,
            "review": {
                "status": "PENDING",
                "plannotator_thread_id": plannotator_thread_id,
            },
            "created_at": utc_now(),
        }
        payload = (_json(manifest) + "\n").encode()
        mpath = d / "manifest.json"
        mpath.write_bytes(payload)
        mpath.chmod(0o444)
        digest = hashlib.sha256(payload).hexdigest()
        index = d / "index.md"
        index.write_text(
            "# RAIB evidence bundle\n\n"
            + "\n".join(
                f"- `{x['reference_id']}` — {x['title']} ({x['sha256']})" for x in refs
            )
            + "\n\nReview status: **PENDING**\n"
        )
        index.chmod(0o444)
        with self._connect() as c:
            c.execute(
                "INSERT OR REPLACE INTO evidence_bundle VALUES(?,?,?,?,?,?,?)",
                (
                    bid,
                    _json(reference_ids),
                    digest,
                    str(d),
                    "PENDING",
                    plannotator_thread_id,
                    utc_now(),
                ),
            )
        return {
            "bundle_id": bid,
            "manifest_sha256": digest,
            "path": str(d),
            "review_status": "PENDING",
        }
