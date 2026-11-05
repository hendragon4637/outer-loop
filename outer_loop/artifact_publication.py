"""Side-effect-free artifact publication and deployment handoff contracts (v1).

This module is an optional integration boundary, not a catalog, hosting platform,
authorization provider, or deployment executor. It never opens source URIs,
runs containers, changes the factory graph, or writes FIES records.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_ID = re.compile(r"^[a-z0-9][a-z0-9._:-]{2,127}$")
_KINDS = {"source", "application", "report", "dataset", "design", "media",
          "skill", "research_package", "evaluation_package", "other"}
_REUSE = {"candidate", "reviewed", "approved", "restricted", "deprecated"}
_ALLOWED_SCHEMES = {"s3", "https", "git+https"}
_DEPLOY_ACTIONS = {"plan", "deploy", "rollback"}


class ContractError(ValueError):
    """An artifact or deployment handoff is invalid or unapproved."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def _reference(value: Any, label: str) -> str:
    _require(isinstance(value, str) and bool(value.strip()), label + " must be text")
    _require(len(value) <= 2048 and not any(c in value for c in "\r\n\t"),
             label + " contains control characters")
    parsed = urlsplit(value)
    _require(parsed.scheme in _ALLOWED_SCHEMES and bool(parsed.netloc),
             label + " must be a supported absolute URI")
    _require(not parsed.username and not parsed.password and not parsed.fragment,
             label + " cannot embed credentials or fragment")
    _require(not parsed.query, label + " cannot embed signed tokens or query parameters")
    _require(".." not in parsed.path.split("/"), label + " cannot contain traversal")
    return value


def validate_artifact(record: dict[str, Any]) -> dict[str, Any]:
    """Check a JSON-serializable publication descriptor; return a clean copy.

    No claim of evaluation authenticity is made. Approval/evidence references
    are attestations until independently reconciled to the existing FIES store.
    """
    _require(isinstance(record, dict), "artifact must be an object")
    _require(record.get("schema_version") == 1, "unsupported artifact schema")
    ident = record.get("artifact_id")
    _require(isinstance(ident, str) and _ID.fullmatch(ident) is not None,
             "invalid artifact_id")
    kind = record.get("kind")
    _require(isinstance(kind, str) and kind in _KINDS, "unsupported artifact kind")
    digest = record.get("sha256")
    _require(isinstance(digest, str) and _SHA256.fullmatch(digest) is not None,
             "invalid artifact digest")
    source = record.get("source")
    _require(isinstance(source, dict), "source must be an object")
    uri = _reference(source.get("uri"), "source.uri")
    _require(source.get("sha256") == digest, "source and artifact digests differ")
    _require(isinstance(record.get("title"), str) and 0 < len(record["title"].strip()) <= 240,
             "title is required")
    _require(isinstance(record.get("reuse_status"), str) and record["reuse_status"] in _REUSE, "invalid reuse status")
    _require(record.get("license") is None or (
        isinstance(record.get("license"), str) and 0 < len(record["license"]) <= 120),
        "invalid license")
    git_commit = source.get("git_commit")
    if uri.startswith("git+https:"):
        _require(isinstance(git_commit, str) and _COMMIT.fullmatch(git_commit) is not None,
                 "git sources must pin a 40-character commit")
    if git_commit is not None:
        _require(isinstance(git_commit, str) and _COMMIT.fullmatch(git_commit) is not None,
                 "invalid git commit")
    _require(isinstance(record.get("fies_refs", []), list) and all(
        isinstance(x, str) and _ID.fullmatch(x) for x in record.get("fies_refs", [])),
        "invalid FIES references")
    _require(isinstance(record.get("derived_from", []), list) and all(
        isinstance(x, str) and _ID.fullmatch(x) for x in record.get("derived_from", [])),
        "invalid lineage references")
    _require(isinstance(record.get("approval_ref"), (str, type(None))),
             "invalid approval reference")
    if record.get("approval_ref") is not None:
        _require(_ID.fullmatch(record["approval_ref"]) is not None,
                 "invalid approval reference")
    return {
        "schema_version": 1, "artifact_id": ident, "title": record["title"].strip(),
        "kind": kind, "sha256": digest, "source": dict(source),
        "reuse_status": record["reuse_status"], "license": record.get("license"),
        "fies_refs": list(record.get("fies_refs", [])),
        "derived_from": list(record.get("derived_from", [])),
        "approval_ref": record.get("approval_ref"),
    }


def validate_deployment_handoff(handoff: dict[str, Any],
                                artifact: dict[str, Any]) -> dict[str, Any]:
    """Validate a *request* to an external operator; never run a deployment."""
    item = validate_artifact(artifact)
    _require(isinstance(handoff, dict) and handoff.get("schema_version") == 1,
             "unsupported deployment handoff")
    _require(isinstance(handoff.get("action"), str) and handoff["action"] in _DEPLOY_ACTIONS, "invalid action")
    _require(handoff.get("artifact_id") == item["artifact_id"], "artifact mismatch")
    _require(handoff.get("artifact_sha256") == item["sha256"], "digest mismatch")
    _require(item["kind"] == "application", "only applications can be deployed")
    _require(item["reuse_status"] == "approved", "artifact is not approved")
    _require(bool(item["fies_refs"]), "verified evidence reference required")
    _require(bool(item["approval_ref"]), "artifact requires approval reference")
    approval = handoff.get("deployment_approval_ref")
    _require(isinstance(approval, str) and _ID.fullmatch(approval) is not None,
             "separate deployment approval reference required")
    target = handoff.get("target")
    _require(isinstance(target, str) and _ID.fullmatch(target) is not None,
             "target must be a configured identifier, never a shell command or URL")
    _require(isinstance(handoff.get("executor"), str) and handoff["executor"] in {"external-operator", "approved-deployment-platform"},
             "deployment must be handed to a separate approved executor")
    _require(isinstance(handoff.get("rollback_ref"), str) and
             bool(handoff["rollback_ref"].strip()) and
             len(handoff["rollback_ref"]) <= 2048,
             "rollback reference required")
    return {
        "schema_version": 1, "action": handoff["action"],
        "artifact_id": item["artifact_id"], "artifact_sha256": item["sha256"],
        "deployment_approval_ref": approval, "target": target,
        "executor": handoff["executor"], "rollback_ref": handoff["rollback_ref"],
    }
