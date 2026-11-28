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
