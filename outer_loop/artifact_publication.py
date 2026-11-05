"""Side-effect-free artifact publication and deployment handoff contracts (v1).

Schema validation never authenticates evidence or approval claims. A separate
reconciliation step requires a snapshot produced by trusted authority adapters.
Nothing here opens URIs, deploys software, or mutates FIES.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlsplit

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_ID = re.compile(r"^[a-z0-9][a-z0-9._:-]{2,127}$")
_KINDS = {"source", "application", "report", "dataset", "design", "media",
          "skill", "research_package", "evaluation_package", "other"}
_REUSE = {"candidate", "reviewed", "approved", "restricted", "deprecated"}
_ALLOWED_SCHEMES = {"s3", "https", "git+https"}
_DEPLOY_ACTIONS = {"plan", "deploy", "rollback"}
_SOURCE_KEYS = {"uri", "sha256", "git_commit"}


class ContractError(ValueError):
    """An artifact or deployment handoff contract is invalid."""


@dataclass(frozen=True)
class AuthoritySnapshot:
    """Already-resolved facts from authenticated canonical authorities."""

    canonical_digests: frozenset[str]
    fies_refs: frozenset[str]
    artifact_approval_refs: frozenset[str]
    deployment_approval_refs: frozenset[str]
    artifact_approval_actor: str
    deployment_approval_actor: str


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def _clean_id(value: Any, label: str) -> str:
    _require(isinstance(value, str) and _ID.fullmatch(value) is not None,
             "invalid " + label)
    return value


def _reference(value: Any, label: str) -> str:
    _require(isinstance(value, str) and value == value.strip() and 0 < len(value) <= 2048,
             label + " must be canonical text")
    _require(all(ord(c) >= 32 and ord(c) != 127 and not c.isspace() for c in value) and "\\" not in value,
             label + " contains unsafe characters")
    _require(value.isascii(), label + " must use an ASCII canonical URI")
    parsed = urlsplit(value)
    _require(parsed.scheme in _ALLOWED_SCHEMES and bool(parsed.netloc),
             label + " must be a supported absolute URI")
    _require(not parsed.username and not parsed.password and not parsed.fragment and not parsed.query,
             label + " cannot embed credentials, fragments, or query parameters")
    decoded_parts = unquote(parsed.path).split("/")
    _require(".." not in decoded_parts and "." not in decoded_parts,
             label + " cannot contain encoded or literal traversal")
    _require("%2f" not in value.lower() and "%5c" not in value.lower(),
             label + " cannot contain encoded separators")
    return value


def validate_artifact(record: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a descriptor without authenticating its claims."""
    _require(isinstance(record, dict), "artifact must be an object")
    _require(type(record.get("schema_version")) is int and record["schema_version"] == 1,
             "unsupported artifact schema")
    ident = _clean_id(record.get("artifact_id"), "artifact_id")
    kind = record.get("kind")
    _require(type(kind) is str and kind in _KINDS, "unsupported artifact kind")
    digest = record.get("sha256")
    _require(type(digest) is str and _SHA256.fullmatch(digest) is not None,
             "invalid artifact digest")
    source = record.get("source")
    _require(isinstance(source, dict), "source must be an object")
    uri = _reference(source.get("uri"), "source.uri")
    _require(source.get("sha256") == digest, "source and artifact digests differ")
    title = record.get("title")
    _require(type(title) is str and title == title.strip() and 0 < len(title) <= 240,
             "title is required")
    reuse = record.get("reuse_status")
    _require(type(reuse) is str and reuse in _REUSE, "invalid reuse status")
    license_name = record.get("license")
    _require(license_name is None or
             (type(license_name) is str and license_name == license_name.strip()
              and 0 < len(license_name) <= 120 and all(ord(c) >= 32 for c in license_name)),
             "invalid license")
    git_commit = source.get("git_commit")
    if uri.startswith("git+https:"):
        _require(type(git_commit) is str and _COMMIT.fullmatch(git_commit) is not None,
                 "git sources must pin a 40-character commit")
    if git_commit is not None:
        _require(type(git_commit) is str and _COMMIT.fullmatch(git_commit) is not None,
                 "invalid git commit")
    fies_refs = record.get("fies_refs", [])
    derived = record.get("derived_from", [])
    _require(type(fies_refs) is list and all(type(x) is str and _ID.fullmatch(x) for x in fies_refs),
             "invalid FIES references")
    _require(type(derived) is list and all(type(x) is str and _ID.fullmatch(x) for x in derived),
             "invalid lineage references")
    approval = record.get("approval_ref")
    _require(approval is None or (type(approval) is str and _ID.fullmatch(approval)),
             "invalid approval reference")
    clean_source = {key: source[key] for key in _SOURCE_KEYS if key in source}
    return {
        "schema_version": 1, "artifact_id": ident, "title": title, "kind": kind,
        "sha256": digest, "source": clean_source, "reuse_status": reuse,
        "license": license_name, "fies_refs": list(fies_refs),
        "derived_from": list(derived), "approval_ref": approval,
        "authority_status": "unverified",
    }


def validate_deployment_handoff(handoff: dict[str, Any],
                                artifact: dict[str, Any]) -> dict[str, Any]:
    """Validate shape only; returned claims remain explicitly unverified."""
    item = validate_artifact(artifact)
    _require(isinstance(handoff, dict) and type(handoff.get("schema_version")) is int
             and handoff["schema_version"] == 1, "unsupported deployment handoff")
    action = handoff.get("action")
    _require(type(action) is str and action in _DEPLOY_ACTIONS, "invalid action")
    _require(handoff.get("artifact_id") == item["artifact_id"], "artifact mismatch")
    _require(handoff.get("artifact_sha256") == item["sha256"], "digest mismatch")
    _require(item["kind"] == "application", "only applications can be deployed")
    _require(item["reuse_status"] == "approved", "artifact is not declared approved")
    _require(bool(item["fies_refs"]), "evidence reference required")
    _require(bool(item["approval_ref"]), "artifact approval reference required")
    deployment_approval = _clean_id(
        handoff.get("deployment_approval_ref"), "deployment approval reference")
    target = _clean_id(handoff.get("target"), "target")
    executor = handoff.get("executor")
    _require(type(executor) is str and executor in
             {"external-operator", "approved-deployment-platform"},
             "deployment must be handed to a separate approved executor")
    rollback = _clean_id(handoff.get("rollback_ref"), "rollback reference")
    return {
        "schema_version": 1, "action": action, "artifact_id": item["artifact_id"],
        "artifact_sha256": item["sha256"],
        "artifact_approval_ref": item["approval_ref"],
        "fies_refs": list(item["fies_refs"]),
        "deployment_approval_ref": deployment_approval, "target": target,
        "executor": executor, "rollback_ref": rollback,
        "authorization_status": "unverified",
    }


def reconcile_deployment_handoff(
    handoff: dict[str, Any], artifact: dict[str, Any], authorities: AuthoritySnapshot
) -> dict[str, Any]:
    """Bind a valid handoff to facts resolved from authenticated authorities."""
    clean = validate_deployment_handoff(handoff, artifact)
    _require(isinstance(authorities, AuthoritySnapshot),
             "trusted authority snapshot required")
    _require(clean["artifact_sha256"] in authorities.canonical_digests,
             "canonical artifact digest not verified")
    _require(set(clean["fies_refs"]).issubset(authorities.fies_refs),
             "FIES references not verified")
    _require(clean["artifact_approval_ref"] in authorities.artifact_approval_refs,
             "artifact approval not verified")
    _require(clean["deployment_approval_ref"] in authorities.deployment_approval_refs,
             "deployment approval not verified")
    _require(bool(authorities.artifact_approval_actor)
             and bool(authorities.deployment_approval_actor)
             and authorities.artifact_approval_actor != authorities.deployment_approval_actor,
             "artifact and deployment approvals require distinct authenticated actors")
    return {
        **clean,
        "authorization_status": "verified",
        "artifact_approval_actor": authorities.artifact_approval_actor,
        "deployment_approval_actor": authorities.deployment_approval_actor,
    }
