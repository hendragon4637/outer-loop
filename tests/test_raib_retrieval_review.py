import hashlib
import json
import sqlite3

import pytest

from outer_loop.reference_bank import ReferenceBank
from outer_loop.raib_vnext import RAIBPackages
from outer_loop.raib_embedding_vnext import Catalog
from outer_loop.raib_retrieval_review import review, legacy_binding, derivative_binding, derivative_row
from test_reference_bank import manifest


def digest(data):
    return hashlib.sha256(data).hexdigest()


def documents(items):
    raw = json.dumps(items).encode()
    receipt = json.dumps({"authorization_ref":"owner-chat:test",
        "eligibility_manifest_sha256":digest(raw),
        "bindings":[{k:x.get(k) for k in ("record_type","reference_id","source_revision",
            "source_or_manifest_sha256","outcome")} for x in items if not x["outcome"].startswith("EXCLUDED_")]}).encode()
    return raw,receipt


def apply(root, items, **kwargs):
    raw, receipt = documents(items)
    return review(root,raw,receipt,receipt_sha256=digest(receipt),
                  reviewer="Test Owner",human_confirmed=True,**kwargs)


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "bank"
    bank = ReferenceBank(root)
    RAIBPackages(root)
    items = []
    for rid in ("ref-001","ref-002"):
        src = tmp_path / rid
        src.write_text(rid)
        bank.ingest(src,manifest(rid))
        with bank._connect() as db:
            binding = legacy_binding(db.execute("SELECT * FROM reference_artifact WHERE reference_id=?",(rid,)).fetchone())
        items.append(binding | {"record_type":"legacy","outcome":"BLOCKED_GOVERNANCE_IMPLEMENTATION",
            "previous_status":"PENDING","proposed_status":"APPROVED","authorization_ref":"owner-chat:test"})
    return root,bank,items


def test_source_bound_batch_replay_revoke(setup):
    root,bank,items = setup
    bank.set_quality("ref-001",{"tier":"exploratory_reference","review_status":"APPROVED"})
    assert Catalog(root).sources() == []
    decisions = apply(root,items)["decisions"]
    assert len(Catalog(root).sources()) == 2
    assert all(x["replayed"] for x in apply(root,items)["decisions"])
    assert bank.get("ref-001",actor="principal")["quality"]["tier"] == "exploratory_reference"
    revoke = items[0] | {"outcome":"REVOKE","previous_status":"APPROVED","proposed_status":"PENDING",
                        "previous_event_id":decisions[0]["event_id"]}
    apply(root,[revoke])
    assert [x.rid for x in Catalog(root).sources()] == ["ref-002"]
    with pytest.raises(ValueError):
        apply(root,items)
    assert [x.rid for x in Catalog(root).sources()] == ["ref-002"]


def test_atomic_wrong_binding_and_confirmation(setup):
    root,bank,items = setup
    with pytest.raises(ValueError):
        apply(root,[items[0],items[1] | {"source_revision":"wrong"}])
    assert Catalog(root).sources() == []
    raw,receipt = documents(items)
    with pytest.raises(ValueError):
        review(root,raw,receipt,receipt_sha256=digest(receipt),reviewer="Test",human_confirmed=False)
    with pytest.raises(ValueError):
        review(root,raw+b" ",receipt,receipt_sha256=digest(receipt),reviewer="Test",human_confirmed=True)
    with pytest.raises(ValueError):
        review(root,raw,receipt,receipt_sha256="0"*64,reviewer="Test",human_confirmed=True)


@pytest.mark.parametrize("change",["access","rights","corrupt","reject"])
def test_exclusion_even_with_confirmed_receipt(setup,change):
    root,bank,items = setup
    with bank._connect() as db:
        if change == "access":
            db.execute("UPDATE reference_artifact SET access_tier='evaluator_only' WHERE reference_id='ref-001'")
        elif change == "rights":
            db.execute("UPDATE reference_artifact SET rights_json='{}' WHERE reference_id='ref-001'")
        elif change == "corrupt":
            h=items[0]["source_or_manifest_sha256"]
            path=root/"objects"/"sha256"/h[:2]/h
            path.chmod(0o600)
            path.write_bytes(b"corrupt")
        else:
            bank.set_quality("ref-001",{"tier":"rejected","review_status":"REJECTED"})
        binding=legacy_binding(db.execute("SELECT * FROM reference_artifact WHERE reference_id='ref-001'").fetchone())
    with pytest.raises(ValueError):
        apply(root,[items[0]|binding])
    assert Catalog(root).sources() == []


def test_material_change_invalidates_approval(setup):
    root,bank,items = setup
    apply(root,items)
    with bank._connect() as db:
        db.execute("UPDATE reference_artifact SET source_revision='changed' WHERE reference_id='ref-001'")
        assert db.execute("SELECT review_status FROM reference_artifact WHERE reference_id='ref-001'").fetchone()[0]=="PENDING"
    assert [x.rid for x in Catalog(root).sources()] == ["ref-002"]
    with pytest.raises(ValueError):
        apply(root,items)


def test_derivative_separate_review(setup,tmp_path):
    from PIL import Image
    root,bank,_ = setup
    packages=RAIBPackages(root)
    source=b"native source"
    h=digest(source)
    path=packages.blob_path(h)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(source)
    rights=json.dumps({"retain_original":True,"create_previews":True})
    with packages.connect() as db:
        db.execute("INSERT INTO package_vnext VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                   ("pkg","Chart","Chart","https://example.org","v1","a"*64,"CC0-1.0",rights,"b"*64,"APPROVED","2026-01-01"))
        db.execute("INSERT INTO package_member_vnext VALUES(?,?,?,?,?,?)",
                   ("pkg","source",h,len(source),"CC0-1.0","text/plain"))
    preview=tmp_path/"preview.png"
    Image.new("RGB",(16,16)).save(preview)
    d=packages.register_derivative("pkg","source",preview,{"source":h},renderer="test",
                                  tool_version="1",kind="authentic_source_preview")
    rid=d["derivative_id"]
    with packages.connect() as db:
        binding=derivative_binding(derivative_row(db,rid))
    item=binding|{"record_type":"derivative","reference_id":rid,"source_or_manifest_sha256":binding["output_sha256"],
                  "outcome":"APPROVE_DERIVATIVE","previous_status":"PENDING","proposed_status":"APPROVED",
                  "authorization_ref":"owner-chat:test"}
    assert not any(x.modality=="image" for x in Catalog(root).sources())
    decision=apply(root,[item])["decisions"][0]
    assert any(x.modality=="image" for x in Catalog(root).sources())
    apply(root,[item|{"outcome":"REVOKE","previous_status":"APPROVED","proposed_status":"PENDING",
                      "previous_event_id":decision["event_id"]}])
    assert not any(x.modality=="image" for x in Catalog(root).sources())


def test_actual_receipt_excludes_noneligible_rows(setup):
    root,bank,items = setup
    excluded = items[1] | {"outcome":"EXCLUDED_RIGHTS","proposed_status":"PENDING"}
    result = apply(root,[items[0],excluded])
    assert len(result["decisions"]) == 1
    assert [x.rid for x in Catalog(root).sources()] == ["ref-001"]
    raw,receipt = documents([items[0],excluded])
    payload=json.loads(receipt)
    payload["bindings"].append({k:excluded.get(k) for k in ("record_type","reference_id","source_revision","source_or_manifest_sha256","outcome")})
    forged=json.dumps(payload).encode()
    with pytest.raises(ValueError):
        review(root,raw,forged,receipt_sha256=digest(forged),reviewer="Test",human_confirmed=True)
