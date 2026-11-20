import hashlib
import stat
import io
import tarfile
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


def test_v3_quality_decisions_are_append_only_idempotent_and_filterable(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    src = tmp_path / "project.tar.gz"
    src.write_bytes(b"complete project source")
    bank.ingest(src, manifest("quality-001"))
    decision = {
        "tier": "strong_functional_reference",
        "review_status": "PENDING",
        "weighted_score": 4.2,
        "hard_gates": {"provenance": True, "rights": True, "retrieval": True},
        "reasons": ["complete runnable source"],
        "evidence_ids": ["ev-native-run"],
        "reviewer": "same-session curator",
        "independent": False,
    }
    first = bank.set_quality("quality-001", decision)
    second = bank.set_quality("quality-001", decision)
    assert first["decision_hash"] == second["decision_hash"]
    assert bank.search("", best_only=True)[0]["reference_id"] == "quality-001"
    assert bank.search("", quality_tier="conformance_fixture") == []
    with bank._connect() as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM reference_quality_history"
            ).fetchone()[0]
            == 1
        )


def test_v3_professional_exemplar_requires_independent_approval(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    src = tmp_path / "x"
    src.write_bytes(b"x")
    bank.ingest(src, manifest("quality-002"))
    pending = {
        "tier": "professional_exemplar",
        "review_status": "PENDING",
        "weighted_score": 4.8,
        "hard_gates": {"provenance": True, "rights": True},
        "independent": False,
    }
    with pytest.raises(ReferenceBankError):
        bank.set_quality("quality-002", pending)
    pending["review_status"] = "APPROVED"
    pending["independent"] = True
    assert bank.set_quality("quality-002", pending)["tier"] == "professional_exemplar"


def test_v3_tar_archive_containment_links_and_limits(tmp_path):
    good = tmp_path / "good.tar.gz"
    with tarfile.open(good, "w:gz") as archive:
        data = b"ok"
        info = tarfile.TarInfo("project/source.txt")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    assert ReferenceBank.inspect_tar(good)["members"] == 1
    for name in ("../escape", "/absolute"):
        bad = tmp_path / (hashlib.sha256(name.encode()).hexdigest() + ".tar")
        with tarfile.open(bad, "w") as archive:
            info = tarfile.TarInfo(name)
            info.size = 1
            archive.addfile(info, io.BytesIO(b"x"))
        with pytest.raises(ReferenceBankError):
            ReferenceBank.inspect_tar(bad)
    link = tmp_path / "link.tar"
    with tarfile.open(link, "w") as archive:
        info = tarfile.TarInfo("project/link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        archive.addfile(info)
    with pytest.raises(ReferenceBankError):
        ReferenceBank.inspect_tar(link)
    with pytest.raises(ReferenceBankError):
        ReferenceBank.inspect_tar(good, max_expanded=1)


def authentic_evidence(source_sha, kind="authentic_native_preview"):
    return {
        "representation_kind": kind,
        "original_sha256": source_sha,
        "renderer_id": "safe-test-renderer",
        "renderer_version": "1.0",
        "recipe_sha256": hashlib.sha256(b"recipe").hexdigest(),
        "content_origin": "source_content",
        "status": "validated",
        "is_authentic_native_content": True,
        "validation": {"content_observed": True, "landmarks": ["actual source pixels"]},
    }


def test_catalog_card_rejected_as_native_preview(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    src = tmp_path / "source.svg"
    src.write_text("<svg><path d='M0 0h10v10z'/></svg>")
    row = bank.ingest(src, manifest("preview-001"))
    card = tmp_path / "card.png"
    card.write_bytes(b"metadata-card")
    with pytest.raises(ReferenceBankError):
        bank.add_preview(
            "preview-001",
            card,
            kind="gallery-card",
            evidence={
                **authentic_evidence(row["sha256"]),
                "representation_kind": "catalog_card",
            },
        )
    rep = bank.add_preview(
        "preview-001",
        card,
        kind="gallery-card",
        evidence={
            "representation_kind": "catalog_card",
            "original_sha256": row["sha256"],
            "renderer_id": "catalog-card",
            "renderer_version": "1",
            "recipe_sha256": hashlib.sha256(b"card").hexdigest(),
            "content_origin": "metadata_only",
            "status": "validated",
            "is_authentic_native_content": False,
            "validation": {"content_observed": False},
        },
    )
    assert rep["evidence"]["is_authentic_native_content"] is False
    assert bank.search("", authentic_preview_only=True) == []


def test_source_derived_preview_roundtrip_and_provenance(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    src = tmp_path / "rocket.svg"
    src.write_text("<svg><path id='rocket' d='M0 10L5 0l5 10z'/></svg>")
    row = bank.ingest(src, manifest("preview-002"))
    rendered = tmp_path / "rocket.png"
    rendered.write_bytes(b"actual-derived-pixels")
    rep = bank.add_preview(
        "preview-002",
        rendered,
        kind="native-svg",
        evidence=authentic_evidence(row["sha256"]),
    )
    got = bank.preview("preview-002", rep["representation_id"])
    assert (
        hashlib.sha256(
            __import__("base64").b64decode(got["content_base64"])
        ).hexdigest()
        == rep["sha256"]
    )
    assert got["evidence"]["original_sha256"] == row["sha256"]
    assert (
        bank.search("", authentic_preview_only=True)[0]["reference_id"] == "preview-002"
    )
    with pytest.raises(IntegrityError):
        bank.set_representation_evidence(
            "preview-002", rep["representation_id"], {**authentic_evidence("0" * 64)}
        )


def test_render_failure_and_unavailable_never_verify(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    src = tmp_path / "unsafe.html"
    src.write_text("<script>fetch('https://example.invalid')</script>")
    bank.ingest(src, manifest("preview-003"))
    unavailable = bank.mark_preview_unavailable(
        "preview-003", "active content cannot be rendered under no-network policy"
    )
    assert unavailable["representation_kind"] == "unavailable"
    assert unavailable["is_authentic_native_content"] is False
    assert bank.search("", authentic_preview_only=True) == []


def test_batched_audit_preserves_denials_when_request_raises(tmp_path):
    bank = ReferenceBank(tmp_path / "bank")
    source = tmp_path / "source.txt"
    source.write_text("synthetic audit reference")
    bank.ingest(source, manifest("public-reference"))
    bank.ingest(source, manifest("private-reference", "evaluator_only"))

    with pytest.raises(AccessDenied), bank._batch_retrieval_audit():
        bank.get("public-reference")
        bank.get("private-reference")

    with bank._connect() as connection:
        events = connection.execute(
            "SELECT actor, reference_id, success, detail FROM retrieval_audit "
            "WHERE action = 'get' ORDER BY rowid DESC LIMIT 2"
        ).fetchall()
    assert [tuple(event) for event in events] == [
        ("principal", "private-reference", 0, "tier denied"),
        ("principal", "public-reference", 1, "ok"),
    ]


def test_multi_intent_does_not_return_when_audit_commit_fails(tmp_path, monkeypatch):
    import sqlite3
    from outer_loop.raib_multi_retrieval_vnext import search_multi

    root = tmp_path / "bank"
    bank = ReferenceBank(root)
    source = tmp_path / "source.txt"
    source.write_text("synthetic audit reference")
    bank.ingest(source, manifest("visible-reference"))

    def fail_write(_bank, events):
        assert any(event[2:4] == ("get", "visible-reference") for event in events)
        raise sqlite3.OperationalError("synthetic audit storage failure")

    monkeypatch.setattr(ReferenceBank, "_write_audit_events", fail_write)
    with pytest.raises(sqlite3.OperationalError, match="synthetic audit storage failure"):
        search_multi(root, [{"category": "Lookup", "queries": ["visible-reference"]}])
