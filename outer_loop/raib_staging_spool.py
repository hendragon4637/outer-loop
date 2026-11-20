"""Staging-only, offline queue for hash-pinned, rights-reviewed Vega specs."""
import argparse
import fcntl
import hashlib
import json
import os
import sqlite3
import stat
import time
from pathlib import Path

from .raib_chart_preview import MAX_INPUT, _spec
from .raib_multi_retrieval_vnext import search_multi
from .raib_vnext import RAIBPackages
from .reference_bank import ReferenceBank

ALLOWED_LICENSES = {"BSD-3-Clause", "CC0-1.0", "MIT", "CC-BY-4.0"}


def verified_bytes(path, expected):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_INPUT:
            raise ValueError("source must be a bounded regular file")
        data = stream.read(MAX_INPUT + 1)
    if len(data) > MAX_INPUT or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("source SHA-256 mismatch")
    _spec(data)
    return data


def validate(item):
    required = ("title", "publisher", "revision", "source_url", "rights_url",
                "license", "sha256", "domain", "rights_receipt")
    if any(not isinstance(item.get(k), str) or not item[k].strip() for k in required):
        raise ValueError("complete rights and provenance receipt required")
    if item["license"] not in ALLOWED_LICENSES or item.get("rights_confirmed") is not True:
        raise ValueError("rights hold")
    if not all(item[k].startswith("https://") for k in ("source_url", "rights_url")):
        raise ValueError("HTTPS provenance required")
    if len(item["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in item["sha256"]):
        raise ValueError("invalid SHA-256")


def enqueue(db, item):
    validate(item)
    key = item["sha256"]
    body = json.dumps(item, sort_keys=True)
    prior = db.execute("select body from jobs where key=?", (key,)).fetchone()
    if prior and prior[0] != body:
        raise ValueError("conflicting provenance for identical bytes")
    db.execute("insert or ignore into jobs values(?,?,'QUEUED',0,null)", (key, body))
    db.commit()


def process(root, item):
    validate(item)
    key = item["sha256"]
    source = root / "inbox" / (key + ".json")
    data = verified_bytes(source, key)
    canonical_input = root / "verified" / (key + ".json")
    canonical_input.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        with canonical_input.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        verified_bytes(canonical_input, key)
    bank = ReferenceBank(root / "bank")
    ident = "spool-" + key
    bank.ingest(canonical_input, {
        "reference_id": ident, "family_id": item.get("family", ident),
        "title": item["title"], "description": item["title"], "domain": item["domain"],
        "modality": "document", "license": item["license"], "access_tier": "reviewable",
        "source_url": item["source_url"], "source_revision": item["revision"],
        "publisher": item["publisher"], "expected_sha256": key,
        "rights": {"retain_original": True, "create_previews": True},
    })
    packages = RAIBPackages(root / "bank")
    packages.reindex_legacy()
    intent = [{"category": item["domain"], "queries": [item["title"]]}]
    result = search_multi(root / "bank", intent, per_intent_limit=10)
    if not any(ref["reference_id"] == ident for ref in result["groups"][0]["references"]):
        raise ValueError("staged artifact missing from retrieval")
    if packages.search_legacy(item["title"], approved_only=True):
        raise ValueError("unexpected approved legacy result")
    verified_bytes(bank._object_path(key), key)
    return {"reference_id": ident, "sha256": key, "quality": "PENDING",
            "retrieval_verified": True, "completed_at": time.time()}


def run(root, manifest):
    root = Path(root).resolve(strict=True)
    if root.parent != Path("/stage") or root.name != "state":
        raise ValueError("run only with staging state mounted at /stage/state")
    with (root / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect(root / "queue.sqlite3") as db:
            db.execute("pragma journal_mode=WAL")
            db.execute("create table if not exists jobs(key primary key,body,status,attempts,receipt)")
            db.execute("update jobs set status='QUEUED' where status='RUNNING' and attempts<3")
            db.execute("update jobs set status='FAILED' where status='RUNNING' and attempts>=3")
            db.commit()
            for item in json.loads(Path(manifest).read_text()):
                enqueue(db, item)
            for key, body in db.execute(
                    "select key,body from jobs where status='QUEUED' order by key limit 10").fetchall():
                db.execute("update jobs set status='RUNNING',attempts=attempts+1 where key=?", (key,))
                db.commit()
                try:
                    receipt = process(root, json.loads(body))
                except (ValueError, OSError) as exc:
                    status, receipt = "QUARANTINED", {"reason": str(exc)[:350]}
                else:
                    status = "STAGED_COMPLETE"
                db.execute("update jobs set status=?,receipt=? where key=?",
                           (status, json.dumps(receipt), key))
                db.commit()
            print(json.dumps(dict(db.execute("select status,count(*) from jobs group by status"))))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root")
    p.add_argument("manifest")
    a = p.parse_args()
    run(a.root, a.manifest)


if __name__ == "__main__":
    main()
