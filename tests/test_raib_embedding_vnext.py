import json
import sqlite3
from contextlib import contextmanager

import pytest

from outer_loop.raib_embedding_vnext import (Catalog, Source, VectorStore,
    allowed, normalized, rank, sync, DIM)
from outer_loop.raib_embedding_retrieval_vnext import augment, fuse


def v(i):
    result = [0.0] * DIM
    result[i] = 1
    return result


class Backend:
    @contextmanager
    def open(self):
        yield self
    def embed(self, engine, text, query=False):
        return v(0) if "chart" in text else v(1)
    def image(self, engine, data):
        return v(0)


class FakeCatalog:
    def __init__(self, sources):
        self.items = sources
    def sources(self):
        return list(self.items)
    def image(self, source):
        return b"fixture"

    def image_is_current(self, source):
        return True


def test_cache_sync_revocation_and_corruption(tmp_path):
    a = Source("legacy_reference", "a", "text", text="chart")
    b = Source("legacy_reference", "b", "text", text="chart")
    c = Source("legacy_reference", "c", "text", text="dog")
    catalog = FakeCatalog([a, b, c])
    store = VectorStore(tmp_path / "v.sqlite3")
    assert a.key == b.key
    assert sync(catalog, store, Backend())["written"] == 2
    assert sync(catalog, store, Backend())["written"] == 0
    assert [x["reference_id"] for x in rank(catalog, store, Backend(), "chart", .75)] == ["a", "b"]
    catalog.items = [b, c]
    assert [x["reference_id"] for x in rank(catalog, store, Backend(), "chart", .75)] == ["b"]
    catalog.items = [c]
    sync(catalog, store, Backend())
    assert store.get(a.key) is None
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE vectors SET vector=?", (b"bad",))
    assert store.get(c.key) is None
    assert sync(catalog, store, Backend())["written"] == 1


def test_modality_threshold_and_gap(tmp_path):
    a = Source("legacy_reference", "a", "text", text="dog")
    b = Source("legacy_reference", "b", "image", image_sha="a"*64)
    catalog = FakeCatalog([a, b])
    store = VectorStore(tmp_path / "v.sqlite3")
    sync(catalog, store, Backend())
    assert rank(catalog, store, Backend(), "chart", .75) == []
    assert rank(catalog, store, Backend(), "chart", .75, .75)[0]["reference_id"] == "b"


def test_invalid_vector_and_rights():
    for bad in ([0]*DIM, [float("nan")]*DIM, [1]):
        with pytest.raises(ValueError):
            normalized(bad)
    assert allowed(json.dumps({"retain_original": True, "create_previews": True}))
    assert not allowed(json.dumps({"retain_original": True, "create_previews": True,
                                    "create_embeddings": False}))
    assert not allowed("[]")


def test_fusion_deterministic_and_fallback(monkeypatch):
    a = {"record_type": "legacy_reference", "reference_id": "a"}
    b = {"record_type": "legacy_reference", "reference_id": "b"}
    assert fuse([a], [("text", b), ("image", b)], lexical_weight=1) == [b, a]
    assert fuse([a], [("text", b)]) == [a, b]
    monkeypatch.delenv("OUTER_LOOP_RAIB_EMBEDDING_MODE", raising=False)
    ranked = [a]
    assert augment(None, "", [], ranked, None, None, None, None) == (ranked, False)
    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_MODE", "hybrid")
    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_SOCKET", "/no-such-raib-socket")
    assert augment(None, "chart", [], ranked, None, None, None, None) == (ranked, False)


def test_real_schema_read_only_and_revoke(tmp_path):
    from outer_loop.raib_vnext import RAIBPackages
    from outer_loop.reference_bank import ReferenceBank
    root = tmp_path / "bank"
    root.mkdir()
    ReferenceBank(root)
    packages = RAIBPackages(root)
    rights = json.dumps({"retain_original": True, "create_previews": True})
    with packages.connect() as db:
        db.execute("INSERT INTO package_vnext VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   ("pkg-a", "Chart", "Metrics", "https://example.org", "v1",
                    "a"*64, "CC0", rights, "b"*64, "APPROVED", "2026-01-01"))
        db.execute("INSERT INTO package_vnext VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   ("pkg-p", "Pending", "Metrics", "https://example.org", "v1",
                    "c"*64, "CC0", rights, "d"*64, "PENDING", "2026-01-01"))
    cat = Catalog(root)
    assert [(x.rid, x.modality) for x in cat.sources()] == [("pkg-a", "text")]
    with packages.connect() as db:
        db.execute("UPDATE package_vnext SET quality_status='REJECTED' WHERE package_id='pkg-a'")
    assert cat.sources() == []


def test_cached_native_preview_revalidated_before_worker_and_client_ranking(tmp_path, monkeypatch):
    from outer_loop import raib_embedding_retrieval_vnext as client
    from outer_loop.raib_embedding_vnext import digest
    from outer_loop.raib_vnext import RAIBPackages
    from outer_loop.reference_bank import ReferenceBank

    root = tmp_path / "bank"
    root.mkdir()
    ReferenceBank(root)
    packages = RAIBPackages(root)
    preview = b"fixture preview bytes"
    checksum = digest(preview)
    path = packages.blob_path(checksum, derivative=True)
    path.parent.mkdir(parents=True)
    path.write_bytes(preview)
    rights = json.dumps({"retain_original": True, "create_previews": True})
    with packages.connect() as db:
        db.execute("INSERT INTO package_vnext VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   ("pkg", "chart", "chart", "https://example.org", "v1", "a"*64,
                    "CC0", rights, "b"*64, "APPROVED", "2026-01-01"))
        db.execute("INSERT INTO package_member_vnext VALUES(?,?,?,?,?,?)",
                   ("pkg", "file", "c"*64, 10, "CC0", "text/plain"))
        db.execute("INSERT INTO derivative_vnext VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   ("preview", "pkg", "file", "c"*64, checksum, "d"*64, "test",
                    "1", "native_preview", "APPROVED", "2026-01-01"))

    catalog = Catalog(root)
    store = VectorStore(tmp_path / "vectors.db")
    assert sync(catalog, store, Backend())["written"] == 2
    hits = rank(catalog, store, Backend(), "chart", .75, .75)
    image_hits = [hit for hit in hits if hit["modality"] == "image"]
    assert len(image_hits) == 1
    path.write_bytes(b"tampered")
    assert [hit["modality"] for hit in rank(catalog, store, Backend(), "chart", .75, .75)] == ["text"]

    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_MODE", "hybrid")
    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_SOCKET", "/scratch/worker.sock")
    monkeypatch.setattr(client, "request", lambda *_: image_hits)
    ranked = [{"record_type": "legacy_reference", "reference_id": "lexical"}]
    assert augment(root, "chart", [], ranked, packages, None, None, None) == (ranked, False)



def test_webp_normalizes_to_png_and_text_cache_key_stays_compatible(tmp_path, monkeypatch):
    import io
    import sys
    import types
    from pathlib import Path
    from PIL import Image
    from outer_loop.raib_embedding_vnext import (normalize_preview_png, LiteRT,
        FORMAT, MODEL_SHA, MODEL_REV, canonical, digest)
    raw = io.BytesIO()
    Image.new("RGBA", (1280, 720), (10, 20, 30, 128)).save(raw, format="WEBP", lossless=True)
    data = raw.getvalue()
    png = normalize_preview_png(data)
    assert png == normalize_preview_png(data)
    with Image.open(io.BytesIO(png)) as image:
        assert image.format == "PNG" and image.mode == "RGB"
        assert image.size == (1024, 576)
    seen = []
    class Content:
        @staticmethod
        def ImageFile(path):
            path = Path(path)
            assert path.suffix == ".png"
            assert path.read_bytes() == png
            seen.append(path)
            return path
    monkeypatch.setitem(sys.modules, "litert_lm", types.SimpleNamespace(Content=Content))
    engine = types.SimpleNamespace(compute_embedding=lambda _: types.SimpleNamespace(embedding=v(0)))
    backend = object.__new__(LiteRT)
    backend.scratch = tmp_path
    assert backend.image(engine, data) == tuple(v(0))
    assert not seen[0].exists()
    s = Source("legacy_reference", "a", "text", text="chart")
    old = digest(canonical([MODEL_SHA, MODEL_REV, FORMAT, DIM, "text",
                            "search result", digest(b"chart")]))
    assert s.key == old
    image = Source("legacy_reference", "b", "image", image_sha=digest(data))
    assert image.key != digest(canonical([MODEL_SHA, MODEL_REV, FORMAT, DIM, "image",
                                         "image", digest(data)]))


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_normalization_bounds_and_metadata(fmt):
    import io
    from PIL import Image
    from outer_loop.raib_embedding_vnext import normalize_preview_png, MAX_IMAGE
    buf = io.BytesIO()
    Image.new("RGB", (16, 12), "blue").save(buf, format=fmt)
    out = normalize_preview_png(buf.getvalue())
    with Image.open(io.BytesIO(out)) as pic:
        assert pic.format == "PNG" and pic.size == (16, 12)
        assert not pic.getexif()
    for bad in (b"broken", b"", b"x" * (MAX_IMAGE + 1)):
        with pytest.raises((OSError, ValueError)):
            normalize_preview_png(bad)


def test_incomplete_text_is_not_a_healthy_gap_and_cooldown_is_visible(tmp_path):
    text = Source("legacy_reference", "a", "text", text="chart")
    image = Source("legacy_reference", "b", "image", image_sha="a"*64)
    cat = FakeCatalog([text, image])
    store = VectorStore(tmp_path / "v.db")
    with pytest.raises(ValueError, match="text index not ready"):
        rank(cat, store, Backend(), "chart", .75, require_text_complete=True)
    store.put(text.key, v(0))
    assert rank(cat, store, Backend(), "dog", .75, require_text_complete=True) == []
    import time
    report = sync(cat, store, Backend(), failures={image.key:time.monotonic()+300})
    assert report["missing"] == 1 and report["deferred"] == 1


def test_conservative_lexical_gap_rule():
    from outer_loop.raib_embedding_retrieval_vnext import conservative_fuse
    def row(rid, matches):
        return {"record_type":"legacy_reference", "reference_id":rid, "matched_queries":matches}
    weak = row("weak", ["load", "curves", "chart"])
    exact = row("exact", ["asteroid drilling load curves"])
    strong = row("strong", ["asteroid","drilling","curves"])
    dense = row("dense", [])
    assert conservative_fuse([weak], [], "Gap control", ["asteroid drilling load curves"]) == []
    assert conservative_fuse([weak,exact,strong], [], "Gap control",
                             ["asteroid drilling load curves"]) == [exact,strong]
    assert conservative_fuse([weak], [("text", weak),("text",dense)], "Gap control",
                             ["asteroid drilling load curves"]) == [weak,dense]
    assert conservative_fuse([row("single",["chart"])], [], "Analytics", ["chart"])[0]["reference_id"] == "single"
    assert conservative_fuse([row("alias",["analytics"])], [], "Analytics", ["dashboard layout"]) == []
    assert conservative_fuse([row("category",["gap control"])], [], "Gap control", ["unmatched phrase"]) == []


def test_provisional_success_empty_shadow_and_failure_fallback(monkeypatch):
    from outer_loop import raib_embedding_retrieval_vnext as client
    text = Source("legacy_reference", "a", "text", text="curves")
    weak = {"record_type":"legacy_reference","reference_id":"a","matched_queries":["curves"]}
    ranked = [weak]
    monkeypatch.setattr(client, "Catalog", lambda _: FakeCatalog([text]))
    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_MODE","hybrid")
    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_SOCKET","/tmp/mock.sock")
    monkeypatch.setenv("OUTER_LOOP_RAIB_HYBRID_GAP_POLICY","conservative")
    monkeypatch.setattr(client, "request", lambda *_: [])
    args = (None,"Gap control",["asteroid drilling load curves"],ranked,None,None,None,None)
    assert augment(*args) == ([],True)
    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_MODE","shadow")
    assert augment(*args) == (ranked,False)
    monkeypatch.setenv("OUTER_LOOP_RAIB_EMBEDDING_MODE","hybrid")
    monkeypatch.setenv("OUTER_LOOP_RAIB_HYBRID_GAP_POLICY","legacy")
    assert augment(*args) == (ranked,False)
    monkeypatch.setenv("OUTER_LOOP_RAIB_HYBRID_GAP_POLICY","conservative")
    def fail(*_):
        raise TimeoutError("unavailable")
    monkeypatch.setattr(client,"request",fail)
    assert augment(*args) == (ranked,False)
    monkeypatch.setattr(client,"request",lambda *_:[{"record_type":"legacy_reference",
                        "reference_id":"a","modality":"text","key":"stale"}])
    assert augment(*args) == (ranked,False)
