import hashlib
import stat
import zipfile
from pathlib import Path
import pytest
from outer_loop.reference_bank import (
    ReferenceBank,
    ReferenceBankError,
    AccessDenied,
    IntegrityError,
)


def manifest(rid="ref-001", tier="worker_original"):
    return {
        "reference_id": rid,
        "family_id": "fam-001",
        "title": "Reference",
        "description": "safe searchable sample",
        "domain": "data",
        "modality": "text",
        "license": "CC0-1.0",
        "access_tier": tier,
        "source_url": "https://example.org/a.txt",
        "source_revision": "v1",
        "publisher": "Example",
        "rights": {
            "retain_original": True,
            "create_previews": True,
            "allow_worker_source": True,
        },
    }


def test_ingest_search_preview_materialize_and_integrity(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    src = tmp_path / "a.txt"
    src.write_text("actual artifact bytes\n")
    got = bank.ingest(src, manifest())
    assert got["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert bank.ingest(src, manifest())["sha256"] == got["sha256"]
    rep = bank.add_preview("ref-001", src, kind="text-preview")
    assert bank.search("searchable")[0]["preview_available"]
    out = bank.preview("ref-001", rep["representation_id"])
    assert out["sha256"] == rep["sha256"]
    assert (
        bank.search("searchable", actor="principal")[0]["original_available"] is False
    )
    mat = bank.materialize("ref-001", "task-001", ttl_seconds=60)
    p = Path(mat["path"])
    assert p.read_bytes() == src.read_bytes() and not (p.stat().st_mode & stat.S_IWUSR)
    with pytest.raises(PermissionError):
        p.write_bytes(b"changed")
    assert bank.cleanup_expired(now=mat["expires_at_epoch"] + 1) == ["task-001"]
    obj = bank._object_path(got["sha256"])
    obj.chmod(0o600)
    obj.write_bytes(b"tampered")
    with pytest.raises(IntegrityError):
        bank.materialize("ref-001", "task-002")


def test_rights_and_role_denials(tmp_path):
    bank = ReferenceBank(tmp_path / "b")
    src = tmp_path / "x"
    src.write_bytes(b"x")
    bad = manifest()
    bad["rights"]["create_previews"] = False
    with pytest.raises(ReferenceBankError):
        bank.ingest(src, bad)
    bank.ingest(src, manifest("hidden-001", "evaluator_only"))
    assert bank.search("", actor="principal") == []
    with pytest.raises(AccessDenied):
        bank.get("hidden-001", actor="principal")
    assert bank.get("hidden-001", actor="evaluator")["reference_id"] == "hidden-001"


def test_archive_containment_and_limits(tmp_path):
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.writestr("safe/a.txt", "ok")
    assert ReferenceBank.inspect_zip(good)["members"] == 1
    for name in ("../escape", "/absolute"):
        p = tmp_path / (hashlib.sha256(name.encode()).hexdigest() + ".zip")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr(name, "bad")
        with pytest.raises(ReferenceBankError):
            ReferenceBank.inspect_zip(p)
    big = tmp_path / "big.zip"
    with zipfile.ZipFile(big, "w") as z:
        z.writestr("x", b"x" * 1024)
    with pytest.raises(ReferenceBankError):
        ReferenceBank.inspect_zip(big, max_expanded=100)


def test_incomplete_and_digest_mismatch_are_not_visible(tmp_path):
    bank = ReferenceBank(tmp_path / "b")
    src = tmp_path / "x"
    src.write_bytes(b"abc")
    m = manifest()
    m["expected_sha256"] = "0" * 64
    with pytest.raises(IntegrityError):
        bank.ingest(src, m)
    assert bank.search("") == []


def test_bundle_is_pending_and_hashed(tmp_path):
    bank = ReferenceBank(tmp_path / "b")
    src = tmp_path / "x"
    src.write_bytes(b"abc")
    bank.ingest(src, manifest())
    b = bank.bundle(["ref-001"])
    assert b["review_status"] == "PENDING"
    p = Path(b["path"]) / "manifest.json"
    assert hashlib.sha256(p.read_bytes()).hexdigest() == b["manifest_sha256"]
    linked = bank.link_pending_review(b["bundle_id"], "msg-review-001")
    assert linked["review_status"] == "PENDING"
    assert (
        bank.review_history("ref-001")[0]["plannotator_thread_id"] == "msg-review-001"
    )
    assert bank.related("ref-001") == []


def test_v2_facets_are_additive_searchable_and_validated(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    src = tmp_path / "model.glb"
    src.write_bytes(b"glTF" + b"\x00" * 32)
    bank.ingest(src, manifest("model-001"))
    record = bank.set_facets(
        "model-001",
        {
            "subdomain": "sample-model",
            "artifact_type": "3d-model",
            "native_tool": "gltf-header-validator",
            "right_scope": "authorized-read-only",
            "validation_status": "native-parsed",
            "quality_evidence": "bronze-reference",
            "provenance_depth": 1,
            "supported_platform": "cross-platform",
            "language": "",
            "format": "glb",
            "tags": ["3d", "sample"],
            "original_kind": "full-original",
            "extraction_ready": True,
        },
    )
    assert record["facets"]["format"] == "glb"
    found = bank.search("", facets={"format": "glb", "extraction_ready": 1})
    assert [item["reference_id"] for item in found] == ["model-001"]
    with pytest.raises(ReferenceBankError):
        bank.set_facets("model-001", {"not_a_facet": "x"})
    with pytest.raises(ReferenceBankError):
        bank.search("", facets={"not_a_facet": "x"})
