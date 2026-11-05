"""Human-guided playbook activation v1.

An opt-in, task-bound acknowledgement and evidence gate. This module never
launches a Claude Skill or creates a slash command: commands are discovered
in the client and supplied as observations. Approval and invocation records
are attestations, not independent client telemetry.

Records are deliberately outside Git worktrees, in base/.rails/activations.
The gate runs before any run worktree or run lock is created.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .intelligence import dependency_placement as placement

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")
_METHODS = frozenset({"bmad", "matt-pocock-skills"})
_ENABLED = "OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION"
# The authority-pack manifest is distinct from the capability catalog.
PRINCIPAL_PACK_MANIFEST = placement.DEFAULT_MANIFEST.with_name("MANIFEST.json")


class ActivationRefused(ValueError):
    """The task has no matching human-approved, evidenced activation."""


def enabled() -> bool:
    return os.environ.get(_ENABLED, "0") == "1"


def _id(value: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ActivationRefused("invalid activation project/task identifier")
    return value


def _path(base_dir: Path, project_id: str, task_spec_id: str) -> Path:
    return Path(base_dir) / ".rails" / "activations" / _id(project_id) / (_id(task_spec_id) + ".json")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _validated_pack() -> tuple[bytes, Path, dict[str, bytes]]:
    """Return validated authority-pack bytes without following pack symlinks."""
    manifest_path = PRINCIPAL_PACK_MANIFEST
    try:
        if manifest_path.is_symlink():
            raise ValueError("pack manifest must not be a symlink")
        pack_root = manifest_path.parent.resolve(strict=True)
        manifest_bytes = manifest_path.read_bytes()
        files = json.loads(manifest_bytes)["files"]
        if not isinstance(files, dict) or not files:
            raise ValueError("empty pack manifest")
        validated: dict[str, bytes] = {}
        for relative_name, expected_digest in files.items():
            if not isinstance(relative_name, str) or not isinstance(expected_digest, str):
                raise ValueError("invalid manifest entry")
            relative = Path(relative_name)
            if relative.is_absolute() or ".." in relative.parts or not relative.parts:
                raise ValueError("manifest path outside pack")
            current = pack_root
            for part in relative.parts:
                current = current / part
                if current.is_symlink():
                    raise ValueError("manifest symlink forbidden")
            candidate = (pack_root / relative).resolve(strict=True)
            if not candidate.is_relative_to(pack_root) or not candidate.is_file():
                raise ValueError("manifest path outside pack")
            content = candidate.read_bytes()
            if not re.fullmatch(r"[0-9a-f]{64}", expected_digest) or _hash_bytes(content) != expected_digest:
                raise ValueError("manifest hash mismatch: " + relative_name)
            validated[relative_name] = content
        if "PRINCIPAL_CORE_OPERATIONS.md" not in validated:
            raise ValueError("principal core missing from manifest")
        return manifest_bytes, pack_root, validated
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ActivationRefused("PLAYBOOK_PACK_INTEGRITY_FAILED") from exc


def _sources(base_dir: Path, project_id: str, task_spec_id: str) -> dict[str, str]:
    path = Path(base_dir) / "workspace" / _id(project_id) / ".outer_loop" / "backlog" / (_id(task_spec_id) + ".json")
    if not path.is_file():
        raise ActivationRefused(f"backlog task not found: {project_id}/{task_spec_id}")
    manifest_bytes, _pack_root, validated = _validated_pack()
    return {
        "task_sha256": _hash_bytes(path.read_bytes()),
        "manifest_sha256": _hash_bytes(manifest_bytes),
        "core_playbook_sha256": _hash_bytes(validated["PRINCIPAL_CORE_OPERATIONS.md"]),
    }


def _write(base_dir: Path, project_id: str, task_spec_id: str, record: dict) -> dict:
    path = _path(base_dir, project_id, task_spec_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic replacement: readers never see half-written JSON.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".activation-", mode="wb", delete=False) as f:
        tmp = Path(f.name)
        f.write(_canonical(record) + b"\n")
    os.replace(tmp, path)
    # FIES mirrors task-bound decisions with source hashes. This is
    # evidence of what the factory recorded, NOT independent proof of a
    # human UI click or actual Claude Skill invocation.
    from .intelligence.store import FIESStore
    FIESStore(base_dir).record_event(
        "playbook_activation." + record["status"],
        {
            "task_spec_id": task_spec_id,
            "proposal_sha256": record["proposal_sha256"],
            "primary_method": record["primary_method"],
            "command": record["command"],
            "sources": record["sources"],
            "human_approval": record.get("human_approval"),
            "invocation": record.get("invocation"),
        },
        project_id=project_id,
        artifact_id=record["sources"]["task_sha256"],
    )
    return record


def get(base_dir: Path, project_id: str, task_spec_id: str) -> dict:
    path = _path(base_dir, project_id, task_spec_id)
    if not path.is_file():
        return {"status": "missing", "project_id": _id(project_id), "task_spec_id": _id(task_spec_id)}
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ActivationRefused("activation record unreadable") from exc
    return rec


def propose(
    base_dir: Path, project_id: str, task_spec_id: str, *,
    domain: str, primary_method: str, selected_capabilities: list[str],
    observations: dict, command: str, command_discovery_ref: str,
    rationale: str,
) -> dict:
    """Register a proposal after Claude has inspected the real client.

    command is the exact observed Claude UI slash command; it is never
    guessed from the capability id. For method-only workflows without a
    registered Skill, supply command='' and describe the approved path
    separately via rationale; this proposal currently requires a real
    command to support an explicit-activation pilot.
    """
    current = get(base_dir, project_id, task_spec_id)
    if current.get("status") in ("approved", "activated"):
        raise ActivationRefused("an approved activation is immutable; start a new task version")
    if not isinstance(command, str) or not command.startswith("/") or any(c.isspace() for c in command) or len(command) > 128:
        raise ActivationRefused("command must be an exact client-observed slash command")
    for name, value in (("command_discovery_ref", command_discovery_ref), ("rationale", rationale)):
        if not isinstance(value, str) or not value.strip():
            raise ActivationRefused(f"{name} required")
    if not isinstance(selected_capabilities, list) or len(selected_capabilities) != len(set(selected_capabilities)):
        raise ActivationRefused("selected capabilities must be unique")
    if primary_method not in selected_capabilities:
        raise ActivationRefused("primary method must be in selected capabilities")
    if domain == "software_engineering":
        if primary_method not in _METHODS or len(set(selected_capabilities) & _METHODS) != 1:
            raise ActivationRefused("software engineering requires exactly one BMAD or Matt Pocock primary workflow")
    manifest = json.loads(placement.DEFAULT_MANIFEST.read_text(encoding="utf-8"))
    ready = placement.preflight(manifest, domain, selected_capabilities, observations)
    if not ready["ready"]:
        raise ActivationRefused("dependency preflight failed: " + "; ".join(ready["errors"]))
    record = {
        "schema_version": 1, "status": "proposed",
        "project_id": _id(project_id), "task_spec_id": _id(task_spec_id),
        "domain": domain, "primary_method": primary_method,
        "selected_capabilities": selected_capabilities,
        "command": command, "command_discovery_ref": command_discovery_ref,
        "rationale": rationale, "preflight_observations": observations,
        "sources": _sources(base_dir, project_id, task_spec_id),
        "proposed_at": _now(),
    }
    record["proposal_sha256"] = _hash_bytes(_canonical(record))
    return _write(base_dir, project_id, task_spec_id, record)


def approve(base_dir: Path, project_id: str, task_spec_id: str, *,
            proposal_sha256: str, command: str, approved_by: str) -> dict:
    """Persist a human decision already checked via human_controls.require.

    This function is intentionally not an authorization boundary by itself:
    its caller must authenticate the person or use the existing human
    confirmation speed bump and audit trail.
    """
    rec = get(base_dir, project_id, task_spec_id)
    if rec.get("status") != "proposed":
        raise ActivationRefused("no pending proposal to approve")
    if proposal_sha256 != rec["proposal_sha256"] or command != rec["command"]:
        raise ActivationRefused("approval does not match the exact proposal and command")
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise ActivationRefused("approved_by required")
    rec["status"] = "approved"
    rec["human_approval"] = {"approved_by": approved_by.strip(), "at": _now(),
                             "proposal_sha256": proposal_sha256, "command": command}
    return _write(base_dir, project_id, task_spec_id, rec)


def record_invocation(base_dir: Path, project_id: str, task_spec_id: str, *,
                      command: str, invocation_ref: str, client: str) -> dict:
    """Client/operator-attested invocation; not proof of actual Skill use."""
    rec = get(base_dir, project_id, task_spec_id)
    if rec.get("status") != "approved":
        raise ActivationRefused("explicit human approval required before invocation")
    if command != rec["command"]:
        raise ActivationRefused("invoked command does not match approved command")
    if any(not isinstance(v, str) or not v.strip() for v in (invocation_ref, client)):
        raise ActivationRefused("client and invocation evidence reference required")
    rec["status"] = "activated"
    rec["invocation"] = {"command": command, "client": client,
                         "invocation_ref": invocation_ref, "at": _now(),
                         "verification": "client-attested-unverified"}
    return _write(base_dir, project_id, task_spec_id, rec)


def require(base_dir: Path, project_id: str, task_spec_id: str) -> dict | None:
    """Fail before creating a worktree when an activation gate is enabled."""
    if not enabled():
        return None
    rec = get(base_dir, project_id, task_spec_id)
    if rec.get("status") != "activated":
        raise ActivationRefused("PLAYBOOK_ACTIVATION_REQUIRED: propose, approve, explicitly activate and record evidence first")
    if rec.get("sources") != _sources(base_dir, project_id, task_spec_id):
        raise ActivationRefused("PLAYBOOK_ACTIVATION_STALE: task or authoritative playbook changed")
    if rec.get("human_approval", {}).get("proposal_sha256") != rec.get("proposal_sha256"):
        raise ActivationRefused("PLAYBOOK_ACTIVATION_INVALID: human approval mismatch")
    if rec.get("invocation", {}).get("command") != rec.get("command"):
        raise ActivationRefused("PLAYBOOK_ACTIVATION_INVALID: invocation does not match approved command")
    return rec
