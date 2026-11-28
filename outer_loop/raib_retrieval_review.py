"""Local operator-only RAIB retrieval review; never an independent quality decision.

The authenticated OS account with write access to the catalog is the trust boundary,
as for existing package review. No MCP mutation or automatic approval is exposed.
The caller must verify the owner's receipt hash out of band.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit
from datetime import datetime, timezone

LICENSES = frozenset("MIT BSD-3-Clause Apache-2.0 CC0-1.0 CC-BY-4.0 CC-BY-SA-4.0 W3C-Document-License ISC Unlicense PSF-2.0 LGPL-2.1-or-later".split()) | {"CC0 1.0"}
HEX = re.compile(r"^[0-9a-f]{64}$")
NATIVE = {"native_preview", "authentic_preview", "authentic_source_preview"}
MAX_PREVIEW = 5 * 1024 * 1024
MAX_BATCH = 1000


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def rights_ok(row):
    try:
        rights = json.loads(row["rights_json"])
        return (row["license"] in LICENSES and isinstance(rights, dict)
                and all(rights.get(k) is True for k in ("retain_original", "create_previews"))
                and all(rights.get(k, True) is True for k in ("allow_ai", "create_embeddings")))
    except (ValueError, TypeError):
        return False


def legacy_binding(row):
    return {"reference_id": row["reference_id"], "source_or_manifest_sha256": row["sha256"],
            "source_revision": row["source_revision"], "source_url_sha256": sha(row["source_url"].encode()),
            "license": row["license"], "rights": json.loads(row["rights_json"]),
            "access_tier": row["access_tier"]}


def derivative_binding(row):
    return {k: row[k] for k in ("derivative_id", "package_id", "member_path", "source_sha256",
                                "output_sha256", "recipe_sha256", "renderer", "tool_version", "kind",
                                "manifest_hash", "source_revision", "source_url_sha256", "license",
                                "member_license", "rights")}


def derivative_row(db, rid):
    row = db.execute("""SELECT d.*, p.manifest_hash, p.source_revision, p.source_url,
        p.license,p.rights_json,p.quality_status AS parent_status,
        m.sha256 AS member_sha,m.size_bytes AS member_size,m.license AS member_license
        FROM derivative_vnext d JOIN package_vnext p ON p.package_id=d.package_id
        JOIN package_member_vnext m ON m.package_id=d.package_id AND m.relative_path=d.member_path
        WHERE d.derivative_id=?""", (rid,)).fetchone()
    if row is None:
        raise ValueError("unknown derivative")
    return dict(row) | {"rights": json.loads(row["rights_json"]),
                        "source_url_sha256": sha(row["source_url"].encode())}


def latest(db, kind, rid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='raib_retrieval_review'").fetchone():
        return None
    return db.execute("""SELECT * FROM raib_retrieval_review WHERE kind=? AND record_id=?
        ORDER BY seq DESC LIMIT 1""", (kind, rid)).fetchone()


def current_legacy(db, row):
    """Fail closed for semantic indexing/serving; quality approval alone is insufficient."""
    try:
        event = latest(db, "legacy", row["reference_id"])
        quality = db.execute("""SELECT review_status,tier FROM reference_quality_history
            WHERE reference_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1""",
                             (row["reference_id"],)).fetchone()
        return (event is not None and event["status"] == "APPROVED"
                and row["review_status"] == "APPROVED" and row["ingest_state"] == "ACCEPTED"
                and row["access_tier"] in {"worker_original", "reviewable"} and rights_ok(row)
                and (quality is None or (quality["review_status"] != "REJECTED"
                     and quality["tier"] not in {"restricted_reference", "rejected"}))
                and event["binding"] == canonical(legacy_binding(row)))
    except (ValueError, TypeError, sqlite3.Error, KeyError):
        return False


def current_derivative(db, row):
    """New producer kind requires a current explicit derivative review.
    Earlier approved native kinds remain compatible when no new review exists.
    """
    try:
        event = latest(db, "derivative", row["derivative_id"])
        if event is None:
            return row["kind"] in {"native_preview", "authentic_preview", "preview"}
        fresh = derivative_row(db, row["derivative_id"])
        return (event["status"] == "APPROVED" and fresh["quality_status"] == "APPROVED"
                and fresh["parent_status"] == "APPROVED" and fresh["kind"] in NATIVE
                and fresh["source_sha256"] == fresh["member_sha"]
                and fresh["member_license"] in LICENSES and rights_ok(fresh)
                and event["binding"] == canonical(derivative_binding(fresh)))
    except (ValueError, TypeError, sqlite3.Error, KeyError):
        return False


def checked_blob(root, folder, key, size=None, limit=None):
    if not isinstance(key, str) or not HEX.fullmatch(key):
        raise ValueError("invalid content hash")
    base = root / folder / "sha256"
    path = base / key[:2] / key
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(base.resolve()):
        raise ValueError("missing or unsafe canonical bytes")
    with path.open("rb") as f:
        length = os.fstat(f.fileno()).st_size
        if length < 1 or (size is not None and length != size) or (limit is not None and length > limit):
            raise ValueError("canonical size mismatch")
        if hashlib.file_digest(f, "sha256").hexdigest() != key:
            raise ValueError("canonical checksum mismatch")
    return path


def require_source(row):
    parsed = urlsplit(row["source_url"])
    if parsed.scheme not in ("https", "http") or not parsed.hostname or not row["source_revision"].strip():
        raise ValueError("missing source provenance")
    if not rights_ok(row):
        raise ValueError("rights/license not cleared")


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS raib_retrieval_review(
        seq INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
        record_id TEXT NOT NULL, binding TEXT NOT NULL, previous_status TEXT NOT NULL,
        status TEXT NOT NULL, previous_event_id TEXT, reviewer TEXT NOT NULL,
        authorization_ref TEXT NOT NULL, receipt_sha256 TEXT NOT NULL,
        manifest_sha256 TEXT NOT NULL, created_at TEXT NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS raib_review_latest
        ON raib_retrieval_review(kind,record_id,seq DESC)""")
    # Keep the old approved-only lexical projection fail-closed on material edits.
    # These triggers never grant approval. They preserve the historical event.
    db.execute("""CREATE TRIGGER IF NOT EXISTS raib_review_legacy_changed
        AFTER UPDATE OF sha256,source_revision,source_url,license,rights_json,access_tier,ingest_state,size_bytes
        ON reference_artifact WHEN OLD.review_status='APPROVED' AND
        (OLD.sha256 IS NOT NEW.sha256 OR OLD.source_revision IS NOT NEW.source_revision OR
         OLD.source_url IS NOT NEW.source_url OR OLD.license IS NOT NEW.license OR
         OLD.rights_json IS NOT NEW.rights_json OR OLD.access_tier IS NOT NEW.access_tier OR
         OLD.ingest_state IS NOT NEW.ingest_state OR OLD.size_bytes IS NOT NEW.size_bytes)
        BEGIN UPDATE reference_artifact SET review_status='PENDING'
        WHERE reference_id=NEW.reference_id; END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS raib_review_legacy_quality_rejected
        AFTER INSERT ON reference_quality_history WHEN
        NEW.review_status='REJECTED' OR NEW.tier IN ('restricted_reference','rejected')
        BEGIN UPDATE reference_artifact SET review_status='PENDING'
        WHERE reference_id=NEW.reference_id AND review_status='APPROVED'; END""")


def check_entry(db, root, item):
    kind, rid = item["record_type"], item["reference_id"]
    if kind == "legacy":
        row = db.execute("SELECT * FROM reference_artifact WHERE reference_id=?", (rid,)).fetchone()
        if row is None:
            raise ValueError("unknown legacy reference")
        binding = legacy_binding(row)
        status = row["review_status"]
        table, field, key = "reference_artifact", "review_status", "reference_id"
    elif kind == "derivative":
        row = derivative_row(db, rid)
        binding = derivative_binding(row)
        status = row["quality_status"]
        table, field, key = "derivative_vnext", "quality_status", "derivative_id"
    else:
        raise ValueError("unsupported review record type")
    if kind == "derivative" and item.get("source_or_manifest_sha256") != binding["output_sha256"]:
        raise ValueError("derivative receipt output hash mismatch")
    if any(item.get(k) != v for k, v in binding.items()):
        raise ValueError("stale or incomplete source binding: " + rid)
    return row, binding, status, table, field, key


def verify_approval(db, root, kind, row):
    require_source(row)
    if kind == "legacy":
        quality = db.execute("""SELECT review_status,tier FROM reference_quality_history
            WHERE reference_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1""",
                             (row["reference_id"],)).fetchone()
        if (row["ingest_state"] != "ACCEPTED" or row["access_tier"] not in {"worker_original", "reviewable"}
                or (quality and (quality["review_status"] == "REJECTED"
                    or quality["tier"] in {"restricted_reference","rejected"}))):
            raise ValueError("access, ingest or quality rejection")
        checked_blob(root, "objects", row["sha256"], row["size_bytes"])
    else:
        if (row["parent_status"] != "APPROVED" or row["kind"] not in NATIVE
                or row["member_sha"] != row["source_sha256"] or row["member_license"] not in LICENSES):
            raise ValueError("parent, derivative kind or member rights/integrity")
        checked_blob(root, "objects", row["source_sha256"], row["member_size"])
        path = checked_blob(root, "derivatives", row["output_sha256"], limit=MAX_PREVIEW)
        from PIL import Image
        with Image.open(path) as image:
            if image.format not in {"PNG", "JPEG", "WEBP"} or image.width * image.height > 20_000_000:
                raise ValueError("unsupported native preview")
            image.verify()


def review(root, manifest_bytes, receipt_bytes, *, receipt_sha256, reviewer, human_confirmed=False):
    """All selected decisions commit together or none do. Existing receipt format
    is supported; excluded rows and package decisions are never silently promoted.
    Revocation requires a new receipt and the current event ID.
    """
    if human_confirmed is not True or not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 160:
        raise ValueError("explicit named owner confirmation required")
    if sha(receipt_bytes) != receipt_sha256:
        raise ValueError("receipt hash mismatch")
    receipt, manifest = json.loads(receipt_bytes), json.loads(manifest_bytes)
    mh = sha(manifest_bytes)
    auth = receipt.get("authorization_ref")
    if receipt.get("eligibility_manifest_sha256") != mh or not isinstance(auth, str) or not auth.strip() or len(auth) > 300:
        raise ValueError("receipt does not bind exact manifest")
    if not isinstance(manifest, list) or not 1 <= len(manifest) <= MAX_BATCH:
        raise ValueError("manifest size outside policy")
    def receipt_key(x):
        return (x["record_type"], x["reference_id"], x.get("source_revision"),
                x.get("source_or_manifest_sha256"), x["outcome"])
    bindings = [receipt_key(x) for x in receipt["bindings"]]
    authorized = {receipt_key(x) for x in manifest if x["outcome"] in
                  {"BLOCKED_GOVERNANCE_IMPLEMENTATION", "ELIGIBLE_PACKAGE", "APPROVE_DERIVATIVE", "REVOKE"}}
    if len(set(bindings)) != len(bindings) or set(bindings) != authorized:
        raise ValueError("receipt binding set mismatch")
    ids = [(x["record_type"], x["reference_id"]) for x in manifest]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate review record")
    selected = [x for x in manifest if x["outcome"] in
                {"BLOCKED_GOVERNANCE_IMPLEMENTATION", "APPROVE_DERIVATIVE", "REVOKE"}]
    if not selected:
        raise ValueError("no eligible decisions")
    root = Path(root).resolve(strict=True)
    path = root / "catalog.sqlite3"
    if path.is_symlink() or not path.is_file():
        raise ValueError("existing local catalog required")
    results = []
    with sqlite3.connect(path, timeout=20) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        schema(db)
        for item in selected:
            kind, rid = item["record_type"], item["reference_id"]
            outcome = item["outcome"]
            if (item.get("authorization_ref") != auth
                    or (outcome == "BLOCKED_GOVERNANCE_IMPLEMENTATION" and kind != "legacy")
                    or (outcome == "APPROVE_DERIVATIVE" and kind != "derivative")):
                raise ValueError("invalid decision scope")
            row, binding, state, table, field, key = check_entry(db, root, item)
            old, target = item["previous_status"], item["proposed_status"]
            if outcome == "REVOKE":
                if (old, target) != ("APPROVED", "PENDING"):
                    raise ValueError("invalid revoke transition")
            elif (old, target) != ("PENDING", "APPROVED"):
                raise ValueError("invalid approval transition")
            prior = latest(db, kind, rid)
            prior_id = prior["event_id"] if prior else None
            expected = item.get("previous_event_id")
            event_id = sha(canonical([receipt_sha256, mh, kind, rid, old, target, expected]).encode())
            if prior_id == event_id:
                if state != target or prior["binding"] != canonical(binding):
                    raise ValueError("stale replay")
                if target == "APPROVED":
                    verify_approval(db, root, kind, row)
                results.append({"record_type":kind,"reference_id":rid,"status":state,"event_id":event_id,"replayed":True})
                continue
            if state != old or expected != prior_id:
                raise ValueError("stale prior state or event: " + rid)
            if target == "APPROVED":
                verify_approval(db, root, kind, row)
            db.execute("""INSERT INTO raib_retrieval_review(event_id,kind,record_id,binding,
                previous_status,status,previous_event_id,reviewer,authorization_ref,
                receipt_sha256,manifest_sha256,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (event_id,kind,rid,canonical(binding),old,target,prior_id,reviewer.strip(),auth,
                        receipt_sha256,mh,datetime.now(timezone.utc).isoformat()))
            changed = db.execute(f"UPDATE {table} SET {field}=? WHERE {key}=? AND {field}=?",
                                 (target,rid,old)).rowcount
            if changed != 1:
                raise ValueError("concurrent state change")
            results.append({"record_type":kind,"reference_id":rid,"status":target,"event_id":event_id,"replayed":False})
    return {"independent":False,"manifest_sha256":mh,"receipt_sha256":receipt_sha256,"decisions":results}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True)
    p.add_argument("--manifest", required=True, type=Path)
    p.add_argument("--receipt", required=True, type=Path)
    p.add_argument("--receipt-sha256", required=True)
    p.add_argument("--reviewer", required=True)
    p.add_argument("--human-confirmed", action="store_true")
    a = p.parse_args(argv)
    result = review(a.root, a.manifest.read_bytes(), a.receipt.read_bytes(),
                    receipt_sha256=a.receipt_sha256, reviewer=a.reviewer,
                    human_confirmed=a.human_confirmed)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
