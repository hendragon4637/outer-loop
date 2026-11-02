#!/usr/bin/env python3
"""Idempotent, metadata-only load of seed_catalog_bundle.v0.1.json into OpenMetadata (pinned to 2.0.x).

Uses createOrUpdate (PUT) endpoints, so re-running changes nothing. Only schema, description and counts are
sent -- never dataset record content. Credentials come from the environment and are never printed:

  OM_URL (default http://localhost:8585)  OM_TOKEN  or  OM_EMAIL + OM_PASSWORD

  ingest_seed_bundle.py --service factory-seed-sandbox            # disposable namespace test
  ingest_seed_bundle.py --service factory-seed-sandbox --delete   # remove that namespace again
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLE = HERE / "seed_catalog_bundle.v0.1.json"
DATASETS = HERE.parent  # seed/v0.1; assets' content_path is relative to it
URL = os.environ.get("OM_URL", "http://localhost:8585").rstrip("/")
SUPPORTED = "2.0."


def call(method: str, path: str, token: str | None = None, body: dict | None = None):
    req = urllib.request.Request(URL + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path} -> {e.code}: {e.read().decode()[:300]}")


def get_token() -> str:
    if os.environ.get("OM_TOKEN"):
        return os.environ["OM_TOKEN"]
    email, pw = os.environ.get("OM_EMAIL"), os.environ.get("OM_PASSWORD")
    if not (email and pw):
        raise SystemExit("set OM_TOKEN, or OM_EMAIL and OM_PASSWORD")
    return call("POST", "/api/v1/users/login", body={"email": email, "password": base64.b64encode(pw.encode()).decode()})["accessToken"]


def columns_for(asset: dict) -> list[dict]:
    """Column names/types come from the first record's keys (JSONL line, or registry `sources[0]`); values are never sent."""
    text = (DATASETS / asset["content_path"]).read_text(encoding="utf-8")
    first = json.loads(text.splitlines()[0]) if asset["content_path"].endswith(".jsonl") else json.loads(text)["sources"][0]
    return [{"name": k, "dataType": "JSON" if isinstance(v, (dict, list)) else "STRING"} for k, v in first.items()]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--service", default="factory-seed", help="database service name (use a -sandbox name to test)")
    ap.add_argument("--delete", action="store_true", help="hard-delete a -sandbox service and everything under it, then exit")
    args = ap.parse_args()

    token = get_token()
    ver = call("GET", "/api/v1/system/version")["version"]
    if not ver.startswith(SUPPORTED):
        raise SystemExit(f"OpenMetadata {ver} not validated; script is pinned to {SUPPORTED}x")

    if args.delete:
        if not args.service.endswith("-sandbox"):
            raise SystemExit("refusing --delete on a non-sandbox service name")
        svc = call("GET", f"/api/v1/services/databaseServices/name/{args.service}", token)
        call("DELETE", f"/api/v1/services/databaseServices/{svc['id']}?recursive=true&hardDelete=true", token)
        gl = call("GET", f"/api/v1/glossaries/name/{args.service}-glossary", token)
        call("DELETE", f"/api/v1/glossaries/{gl['id']}?recursive=true&hardDelete=true", token)
        print(f"deleted {args.service} and its glossary")
        return 0

    b = json.loads(BUNDLE.read_text(encoding="utf-8"))
    s, d, sc = b["services"][0], b["databases"][0], b["schemas"][0]
    call("PUT", "/api/v1/services/databaseServices", token, {
        "name": args.service, "serviceType": s["serviceType"], "description": s["description"],
        "connection": {"config": {"type": s["serviceType"], "sourcePythonClass": "metadata.ingestion.source.database.customdatabase.CustomDatabase"}}})
    call("PUT", "/api/v1/databases", token, {"name": d["name"], "service": args.service, "description": d["description"]})
    call("PUT", "/api/v1/databaseSchemas", token, {"name": sc["name"], "database": f"{args.service}.{d['name']}", "description": sc["description"]})
    tables = [a for a in b["assets"] if a["asset_type"] == "Table"]
    for a in tables:
        call("PUT", "/api/v1/tables", token, {
            "name": a["name"], "databaseSchema": f"{args.service}.{d['name']}.{a['schema']}", "columns": columns_for(a),
            "description": f"{a['description']} (version {a['version']}, {a['record_count']} records)"})
    gname = f"{args.service}-glossary"
    call("PUT", "/api/v1/glossaries", token, {"name": gname, "displayName": "Factory seed glossary",
         "description": "Draft concepts from the factory seed corpus; not reviewed vocabulary."})
    for g in b["glossary_terms"]:
        call("PUT", "/api/v1/glossaryTerms", token, {"glossary": gname, "name": g["name"], "displayName": g["name"],
             "description": f"{g['description']} (status: {g['status']})"})
    print(f"glossary={gname} terms={len(b['glossary_terms'])}")
    print(f"service={args.service} tables={len(tables)} of {len(b['assets'])} assets, OpenMetadata {ver}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
