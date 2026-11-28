"""Optional local RAIB embeddings. Canonical catalog is read-only to this worker.

No model imports, sidecar writes or network access occur in default lexical mode.
The approved catalog itself is the durable work source; a single worker polls it
and computes missing content-addressed vectors in bounded batches.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import socket
import socketserver
import sqlite3
import struct
import tempfile
import time
from dataclasses import dataclass
from typing import Any

from .raib_retrieval_review import current_legacy, current_derivative

MODEL_SHA = "92dcbea108899e5d6e30d919b0744f90d9967e80c67a4ab5503ac16d54f62eb0"
MODEL_REV = "538e6574db281b4fe17993a3212f10c73bd678c6"
DIM = 768
FORMAT = "eg2-440m/litert-lm-0.18.0/CPU/f32-l2/metadata-v1"
IMAGE_FORMAT = FORMAT + "/rgb-png-white-exif-max1024-v1"
MAX_IMAGE = 5 * 1024 * 1024
MAX_MESSAGE = 65536
MAX_QUERY = 480
MAX_CANDIDATES = 100
MAX_SOURCES = 10000
IMAGE_MIME = {"image/png", "image/jpeg", "image/webp"}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode()


def sha_file(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def normalized(value) -> tuple[float, ...]:
    v = tuple(float(x) for x in value)
    if len(v) != DIM or not all(math.isfinite(x) for x in v):
        raise ValueError("invalid embedding")
    norm = math.sqrt(sum(x * x for x in v))
    if not math.isfinite(norm) or norm <= 0:
        raise ValueError("invalid vector norm")
    return tuple(x / norm for x in v)


def cosine(a, b) -> float:
    return max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b, strict=True))))


def allowed(rights_json: str) -> bool:
    try:
        r = json.loads(rights_json)
        return (isinstance(r, dict) and r.get("retain_original") is True
                and r.get("create_previews") is True
                and r.get("create_embeddings", True) is True
                and r.get("allow_ai", True) is True)
    except (TypeError, ValueError):
        return False


def text_payload(*fields) -> str:
    return " ".join(" ".join(str(x or "").split()) for x in fields).strip()[:2048]


@dataclass(frozen=True)
class Source:
    kind: str
    rid: str
    modality: str
    text: str = ""
    path: str = ""
    image_sha: str = ""
    representation: str = ""

    @property
    def key(self) -> str:
        # The reference-to-vector binding is the CURRENT eligible Source, never
        # a cached approval bit. Identical eligible content may share a vector.
        return digest(canonical([MODEL_SHA, MODEL_REV, FORMAT if self.modality == "text" else IMAGE_FORMAT, DIM, self.modality,
                                 "search result" if self.modality == "text" else "image",
                                 digest(self.text.encode()) if self.modality == "text"
                                 else self.image_sha]))

    @property
    def binding(self) -> tuple[str, str, str, str]:
        return self.kind, self.rid, self.modality, self.key


class Catalog:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        self.db = self.root / "catalog.sqlite3"

    def sources(self) -> list[Source]:
        """Single read transaction, no canonical writes, no original bytes."""
        uri = self.db.resolve(strict=True).as_uri() + "?mode=ro"
        output = []
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            for row in db.execute("""
                SELECT r.*, COALESCE(f.tags_json,'[]') AS tags,
                       COALESCE(f.subdomain,'') AS subdomain,
                       COALESCE(f.artifact_type,'') AS artifact_type
                FROM reference_artifact r LEFT JOIN reference_facets f
                  ON f.reference_id=r.reference_id
                WHERE r.review_status='APPROVED' AND r.ingest_state='ACCEPTED'
                  AND r.access_tier != 'evaluator_only'
                ORDER BY r.reference_id
            """):
                if not current_legacy(db, row):
                    continue
                rid = row["reference_id"]
                payload = text_payload(row["title"], row["description"], row["domain"],
                                       row["modality"], row["subdomain"],
                                       row["artifact_type"], row["tags"])
                if payload:
                    output.append(Source("legacy_reference", rid, "text", text=payload))
                for p in db.execute("""
                    SELECT p.* FROM representation p JOIN representation_evidence e
                      ON p.representation_id=e.representation_id
                      AND p.reference_id=e.reference_id
                    WHERE p.reference_id=? AND p.derives_from=?
                      AND e.original_sha256=? AND e.status='validated'
                      AND e.is_authentic_native_content=1
                    ORDER BY p.representation_id LIMIT 8
                """, (rid, row["sha256"], row["sha256"])):
                    if p["mime_type"] in IMAGE_MIME and 0 < p["size_bytes"] <= MAX_IMAGE:
                        output.append(Source("legacy_reference", rid, "image",
                                             path=p["path"], image_sha=p["sha256"],
                                             representation=p["representation_id"]))
            for row in db.execute("""
                SELECT p.*, COALESCE((SELECT f.tags FROM package_fts_vnext f
                    WHERE f.package_id=p.package_id LIMIT 1),'') AS tags
                FROM package_vnext p WHERE p.quality_status='APPROVED'
                ORDER BY p.package_id
            """):
                if not allowed(row["rights_json"]):
                    continue
                rid = row["package_id"]
                payload = text_payload(row["title"], row["description"], row["tags"])
                if payload:
                    output.append(Source("vnext_package", rid, "text", text=payload))
                for p in db.execute("""
                    SELECT d.* FROM derivative_vnext d JOIN package_member_vnext m
                      ON d.package_id=m.package_id AND d.member_path=m.relative_path
                    WHERE d.package_id=? AND d.quality_status='APPROVED'
                      AND d.source_sha256=m.sha256
                      AND d.kind IN ('native_preview','authentic_preview','preview','authentic_source_preview')
                    ORDER BY d.derivative_id LIMIT 8
                """, (rid,)):
                    if not current_derivative(db, p):
                        continue
                    h = p["output_sha256"]
                    if len(h) == 64 and all(c in "0123456789abcdef" for c in h):
                        path = self.root / "derivatives" / "sha256" / h[:2] / h
                        output.append(Source("vnext_package", rid, "image", path=str(path),
                                             image_sha=h, representation=p["derivative_id"]))
            if len(output) > MAX_SOURCES:
                raise ValueError("sidecar exact-search capacity exceeded")
        return output

    def image(self, source: Source) -> bytes:
        path = Path(source.path)
        if path.is_symlink():
            raise ValueError("symlink preview")
        path = path.resolve(strict=True)
        parent = self.root / ("previews" if source.kind == "legacy_reference"
                              else "derivatives")
        path.relative_to(parent.resolve(strict=True))
        if not path.is_file() or not 0 < path.stat().st_size <= MAX_IMAGE:
            raise ValueError("unsafe preview size")
        with path.open("rb") as f:
            data = f.read(MAX_IMAGE + 1)
        if len(data) > MAX_IMAGE or digest(data) != source.image_sha:
            raise ValueError("preview integrity failure")
        return data

    def image_is_current(self, source: Source) -> bool:
        try:
            self.image(source)
        except (OSError, ValueError, RuntimeError):
            return False
        return True


class VectorStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise ValueError("unsafe sidecar database")
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS vectors (
                key TEXT PRIMARY KEY, vector BLOB NOT NULL, sha256 TEXT NOT NULL)""")

    @contextlib.contextmanager
    def connect(self):
        with contextlib.closing(sqlite3.connect(self.path, timeout=2)) as db:
            with db:
                yield db

    def get(self, key):
        with self.connect() as db:
            row = db.execute("SELECT vector,sha256 FROM vectors WHERE key=?", (key,)).fetchone()
        if not row or len(row[0]) != DIM * 4 or digest(row[0]) != row[1]:
            return None
        v = struct.unpack("<" + "f" * DIM, row[0])
        if not all(math.isfinite(x) for x in v) or abs(sum(x*x for x in v)-1) > 1e-4:
            return None
        return v

    def put(self, key, vector):
        packed = struct.pack("<" + "f" * DIM, *normalized(vector))
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO vectors VALUES(?,?,?)",
                       (key, packed, digest(packed)))

    def prune(self, live_keys):
        # Revoke unreferenced vectors, including after approval or rights changes.
        with self.connect() as db:
            stale = [r[0] for r in db.execute("SELECT key FROM vectors")
                     if r[0] not in live_keys]
            db.executemany("DELETE FROM vectors WHERE key=?", ((k,) for k in stale))
        return len(stale)


def normalize_preview_png(data: bytes) -> bytes:
    """Decode verified preview bytes into bounded, deterministic RGB PNG.

    Never change canonical bytes. PNG avoids the pinned LiteRT WebP decoder
    limitation. Flatten alpha onto white, apply EXIF orientation and bound
    output dimensions; no source metadata is copied into the scratch file.
    """
    import io
    from PIL import Image, ImageOps
    if not 0 < len(data) <= MAX_IMAGE:
        raise ValueError("unsafe preview byte count")
    with Image.open(io.BytesIO(data)) as pic:
        if (pic.format not in {"PNG", "JPEG", "WEBP"}
                or not 0 < pic.width * pic.height <= 20_000_000
                or getattr(pic, "n_frames", 1) != 1):
            raise ValueError("unsafe image")
        pic.verify()
    with Image.open(io.BytesIO(data)) as pic:
        pic.load()
        oriented = ImageOps.exif_transpose(pic)
        rgba = oriented.convert("RGBA")
        rgba.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        rgb = Image.new("RGB", rgba.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
        # New RGB image contains no input EXIF, ICC or other metadata.
        output = io.BytesIO()
        rgb.save(output, format="PNG", compress_level=6)
    result = output.getvalue()
    if not 0 < len(result) <= MAX_IMAGE:
        raise ValueError("normalized preview exceeds bound")
    return result


class LiteRT:
    def __init__(self, model, scratch):
        self.model = Path(model).resolve(strict=True)
        self.scratch = Path(scratch)
        if sha_file(self.model) != MODEL_SHA:
            raise ValueError("unexpected model artifact")
        # Dedicated writable runtime cache next to the verified model is required.
        from importlib.metadata import version
        if version("litert-lm") != "0.18.0":
            raise ValueError("unverified LiteRT-LM version")

    @contextlib.contextmanager
    def open(self):
        from litert_lm import Backend, EmbeddingEngine
        cpu = Backend.CPU()
        with EmbeddingEngine(str(self.model), backend=cpu, vision_backend=cpu) as engine:
            yield engine

    def embed(self, engine, text, *, query=False):
        task = "search query" if query else "search result"
        return normalized(engine.compute_embedding(
            f"task: {task} | text: {text}").embedding)

    def image(self, engine, data):
        from litert_lm import Content
        prepared = normalize_preview_png(data)
        with tempfile.TemporaryDirectory(dir=self.scratch) as tmp:
            path = Path(tmp) / "preview.png"
            path.write_bytes(prepared)
            return normalized(engine.compute_embedding(Content.ImageFile(str(path))).embedding)


def sync(catalog, store, backend, limit=8, failures=None):
    sources = catalog.sources()
    live = {s.key for s in sources}
    store.prune(live)
    failures = failures if failures is not None else {}
    now = time.monotonic()
    missing = {}
    for s in sources:
        if store.get(s.key) is None:
            missing.setdefault(s.key, s)
    retryable = [s for s in missing.values() if failures.get(s.key, 0) <= now]
    todo = retryable[:limit]
    if not todo:
        return {"eligible": len(sources), "written": 0, "failed": 0,
                "missing": len(missing), "deferred": len(missing) - len(retryable)}
    written = failed = 0
    with backend.open() as engine:
        for s in todo:
            try:
                vector = (backend.embed(engine, s.text) if s.modality == "text"
                          else backend.image(engine, catalog.image(s)))
                # Recheck current binding after inference before retaining the vector.
                if s.binding in {x.binding for x in catalog.sources()}:
                    store.put(s.key, vector)
                    written += 1
            except (ValueError, OSError, RuntimeError) as exc:
                failures[s.key] = time.monotonic() + 300
                failed += 1
                print(json.dumps({"event": "embedding_failed", "key": s.key,
                                  "error": type(exc).__name__}), flush=True)
    return {"eligible": len(sources), "written": written, "failed": failed,
            "missing": sum(store.get(key) is None for key in missing),
            "deferred": sum(store.get(key) is None and failures.get(key, 0) > time.monotonic()
                            for key in missing)}


def rank(catalog, store, backend, query, text_threshold, visual_threshold=None, *,
         require_text_complete=False):
    sources = catalog.sources()
    available = [(s, store.get(s.key)) for s in sources
                 if s.modality == "text" or visual_threshold is not None]
    if require_text_complete:
        text = [v for s, v in available if s.modality == "text"]
        if not text or any(v is None for v in text):
            raise ValueError("text index not ready; use lexical fallback")
    available = [(s, v) for s, v in available if v is not None]
    if not available:
        return []
    with backend.open() as engine:
        q = backend.embed(engine, query, query=True)
    current = {s.binding: s for s in catalog.sources()}
    scored = []
    for s, v in available:
        if s.binding not in current:
            continue
        score = cosine(q, v)
        threshold = text_threshold if s.modality == "text" else visual_threshold
        if score < threshold:
            continue
        scored.append((score, s))
    scored.sort(key=lambda entry: (-entry[0], entry[1].kind, entry[1].rid,
                                   entry[1].modality))
    hits = []
    seen = set()
    image_checks = 0
    for score, source in scored:
        identity = (source.kind, source.rid, source.modality)
        if identity in seen:
            continue
        if source.modality == "image":
            if image_checks == MAX_CANDIDATES:
                continue
            image_checks += 1
            if not catalog.image_is_current(current[source.binding]):
                continue
        seen.add(identity)
        hits.append({"record_type": source.kind, "reference_id": source.rid,
                     "modality": source.modality, "key": source.key, "score": score})
        if len(hits) == MAX_CANDIDATES:
            break
    return hits


def request(socket_path, query, timeout=2.5):
    """Bounded local client; callers must revalidate each returned binding."""
    data = canonical({"query": query[:MAX_QUERY]}) + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(socket_path))
        sock.sendall(data)
        with sock.makefile("rb") as f:
            raw = f.readline(MAX_MESSAGE + 1)
    if len(raw) > MAX_MESSAGE or not raw.endswith(b"\n"):
        raise ValueError("invalid sidecar response size")
    result = json.loads(raw)
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise ValueError("sidecar query failed")
    hits = result["hits"]
    if not isinstance(hits, list) or len(hits) > MAX_CANDIDATES:
        raise ValueError("invalid sidecar response")
    return hits


def serve(catalog, store, backend, socket_path, text_threshold, visual_threshold, batch, interval):
    path = Path(socket_path)
    if not path.is_absolute() or path.exists() or path.is_symlink():
        raise ValueError("socket must be a new absolute path")
    if path.parent.stat().st_uid != os.getuid() or path.parent.stat().st_mode & 0o077:
        raise ValueError("socket directory must be private to service user")

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(3)
            try:
                raw = self.rfile.readline(4097)
                if len(raw) > 4096:
                    raise ValueError("oversized request")
                value = json.loads(raw)
                query = value["query"]
                if not isinstance(query, str) or not 1 <= len(query) <= MAX_QUERY:
                    raise ValueError("invalid query")
                hits = rank(catalog, store, backend, query, text_threshold, visual_threshold,
                            require_text_complete=True)
                response = {"ok": True, "hits": hits}
            except Exception as exc:
                print(json.dumps({"event": "query_failed", "error": type(exc).__name__}), flush=True)
                response = {"ok": False}
            try:
                self.wfile.write(canonical(response) + b"\n")
            except OSError:
                pass

    failures = {}
    previous_umask = os.umask(0o077)
    try:
        with socketserver.UnixStreamServer(str(path), Handler) as server:
            path.chmod(0o600)
            server.timeout = 1
            next_sync = 0.0
            while True:
                server.handle_request()
                if time.monotonic() >= next_sync:
                    try:
                        report = sync(catalog, store, backend, batch, failures)
                        print(json.dumps({"event": "sync", **report}), flush=True)
                    except Exception as exc:
                        print(json.dumps({"event": "sync_failed",
                                          "error": type(exc).__name__}), flush=True)
                    next_sync = time.monotonic() + interval
    finally:
        os.umask(previous_umask)
        if path.is_socket():
            path.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank-root", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--socket", required=True)
    parser.add_argument("--text-threshold", type=float, default=0.75)
    parser.add_argument("--visual-threshold", type=float, default=None)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--interval", type=float, default=30)
    args = parser.parse_args(argv)
    if not 0 <= args.text_threshold <= 1 or (args.visual_threshold is not None
            and not 0 <= args.visual_threshold <= 1):
        parser.error("invalid threshold")
    if not 1 <= args.batch <= 32 or not 5 <= args.interval <= 3600:
        parser.error("invalid batch/interval")
    os.umask(0o077)
    root = Path(args.bank_root).resolve(strict=True)
    state = Path(args.state).resolve()
    if state == root or root in state.parents or state in root.parents:
        parser.error("state must be separate from canonical bank")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
        parser.error("state must be private")
    with (state / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        backend = LiteRT(args.model, state)
        serve(Catalog(root), VectorStore(state / "vectors.sqlite3"), backend,
              args.socket, args.text_threshold, args.visual_threshold, args.batch, args.interval)


if __name__ == "__main__":
    main()
