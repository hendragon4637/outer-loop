"""Read-only discovery and fail-closed import assessment for external playbooks.

This module NEVER fetches, installs, imports, executes or activates external content.
It is a proposal helper for the Claude Desktop Principal, not a security boundary.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

CATALOG = Path(__file__).with_name("registries") / "expertise_sources.v1.json"
_SHA = re.compile(r"^[0-9a-f]{40}$")
_SKILL_PATH = re.compile(r"^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[A-Za-z0-9._/-]+/SKILL\.md$")
_ALLOWED_KINDS = {
    "format", "primary_methodology", "domain_plugin_collection",
    "skill_collection", "community_collection", "discovery_index",
}
_REQUIRED = {"id", "upstream", "kind", "domains", "url", "status",
             "license_verified", "content_reviewed", "host_smoke_verified",
             "revision", "skill_path", "invocation_command"}


def load_catalog(path: Path = CATALOG) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or data.get("policy") != "discovery_only_no_auto_install_no_activation":
        raise ValueError("Unsupported or unsafe expertise catalog")
    sources = data.get("sources")
    if not isinstance(sources, list):
        raise ValueError("sources must be a list")
    known = set()
    for source in sources:
        if not isinstance(source, dict) or not _REQUIRED <= source.keys():
            raise ValueError("Incomplete source metadata")
        ident = source["id"]
        if not isinstance(ident, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", ident):
            raise ValueError("Invalid source ID")
        if ident in known:
            raise ValueError("Duplicate source ID")
        known.add(ident)
        if source["kind"] not in _ALLOWED_KINDS or source["status"] not in {"discovered", "reviewed", "verified", "deprecated"}:
            raise ValueError("Invalid kind or status")
        if not isinstance(source["domains"], list) or not source["domains"] or not all(isinstance(d, str) for d in source["domains"]):
            raise ValueError("Invalid domain mapping")
        if not isinstance(source["url"], str) or not source["url"].startswith("https://github.com/"):
            raise ValueError("Untrusted source URL")
        if any(type(source[k]) is not bool for k in ("license_verified", "content_reviewed", "host_smoke_verified")):
            raise ValueError("Invalid verification flags")
    return data


def discover(domain: str, path: Path = CATALOG) -> list[dict]:
    """Return reference-only candidates for a domain; no side effects."""
    return [
        {"id": s["id"], "kind": s["kind"], "url": s["url"],
         "summary": s.get("summary", ""), "status": s["status"],
         "import_ready": assess_import(s)["ready"]}
        for s in load_catalog(path)["sources"]
        if domain in s["domains"] and s["status"] != "deprecated"
    ]


def assess_import(source: dict) -> dict:
    """Check explicit preconditions. Does not establish trustworthy evidence."""
    reasons = []
    if source.get("kind") in {"format", "discovery_index"}:
        reasons.append("index_or_spec_not_an_installable_skill")
    if source.get("status") != "verified":
        reasons.append("source_not_verified")
    if not source.get("license_verified"):
        reasons.append("individual_license_unverified")
    if not source.get("content_reviewed"):
        reasons.append("prompt_and_bundle_not_reviewed")
    if not source.get("host_smoke_verified"):
        reasons.append("actual_human_client_smoke_missing")
    if not isinstance(source.get("revision"), str) or not _SHA.fullmatch(source["revision"]):
        reasons.append("immutable_upstream_commit_missing")
    if not isinstance(source.get("skill_path"), str) or not _SKILL_PATH.fullmatch(source["skill_path"]):
        reasons.append("safe_specific_skill_path_missing")
    if not isinstance(source.get("invocation_command"), str) or not source["invocation_command"].strip():
        reasons.append("real_supported_invocation_unverified")
    return {"ready": not reasons, "reasons": reasons}


def main() -> None:
    parser = argparse.ArgumentParser(description="Discover external expertise candidates, without installing")
    parser.add_argument("--domain", required=True, help="Existing catalog domain ID")
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    args = parser.parse_args()
    print(json.dumps({"domain": args.domain, "candidates": discover(args.domain, args.catalog)},
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
