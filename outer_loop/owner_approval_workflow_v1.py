"""Owner-workstation-only, persistent authorization workflow.

Enrollment happens once per Owner workstation. Each future project requires one
explicit Owner confirmation of the exact, independently displayed policy digest.
The private signing key never leaves the Owner workstation.

This CLI intentionally does NOT infer consent from Plannotator, a model message,
or a remote service: none of those authenticate an Owner's cryptographic intent.
No unattended signer, server, agent-controlled signing endpoint, or secret sync.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import autonomy_owner_v1 as owner, autonomy_policy_v1 as policy

DEFAULT_HOME = Path.home() / ".outer-loop-owner"
DEFAULT_CONFIG = DEFAULT_HOME / "approval-config.json"
PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
REMOTE = re.compile(r"^[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+$")
DIGEST = re.compile(r"^[a-f0-9]{64}$")
SSH_FLAGS = ("-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes")


class OwnerApprovalError(ValueError):
    """A validation or Owner-action failure; no policy was authorized."""


def _validate_project(project: str) -> str:
    if not PROJECT.fullmatch(project):
        raise OwnerApprovalError("invalid project identifier")
    return project


def _validate_remote(remote: str) -> str:
    if not REMOTE.fullmatch(remote) or remote.startswith("-"):
        raise OwnerApprovalError("remote must be user@host (no port or shell syntax)")
    return remote


def _private_file(path: Path, data: bytes) -> None:
    """Write new owner-side files atomically, without replacing existing ones."""
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def enroll(remote: str, *, config_path: Path = DEFAULT_CONFIG, key_dir: Path = DEFAULT_HOME) -> dict:
    """Store a reusable workstation identity and pinned SSH destination."""
    remote = _validate_remote(remote)
    key_dir = key_dir.expanduser().resolve()
    config_path = config_path.expanduser().resolve()
    if config_path.exists():
        raise OwnerApprovalError("already enrolled; refusing to change owner identity or SSH destination")
    key_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    if key_dir.stat().st_mode & 0o077:
        raise OwnerApprovalError("owner key directory must not be group/world accessible")
    priv, pub = key_dir / "owner.key", key_dir / "owner.pub"
    if priv.exists() != pub.exists():
        raise OwnerApprovalError("partial key enrollment; repair manually, do not rotate silently")
    if not priv.exists():
        owner.keygen(key_dir)
    from cryptography.hazmat.primitives import serialization as ser
    key = ser.load_pem_private_key(priv.read_bytes(), password=None)
    public = key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)
    if public != pub.read_bytes():
        raise OwnerApprovalError("private and public Owner keys do not match")
    obj = {
        "version": 1, "remote": remote, "key_dir": str(key_dir),
        "fingerprint_sha256": hashlib.sha256(public).hexdigest(),
    }
    config_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private_file(config_path, (json.dumps(obj, sort_keys=True, indent=2) + "\n").encode())
    return {"config": str(config_path), "public_fingerprint": obj["fingerprint_sha256"], "remote": remote}


def load_config(config_path: Path = DEFAULT_CONFIG) -> dict:
    path = config_path.expanduser().resolve()
    if path.stat().st_mode & 0o077:
        raise OwnerApprovalError("Owner approval config must have mode 0600")
    obj = json.loads(path.read_text())
    if set(obj) != {"version", "remote", "key_dir", "fingerprint_sha256"} or obj["version"] != 1:
        raise OwnerApprovalError("invalid Owner enrollment config")
    _validate_remote(obj["remote"])
    if not DIGEST.fullmatch(str(obj["fingerprint_sha256"])):
        raise OwnerApprovalError("invalid Owner key fingerprint")
    key_dir = Path(obj["key_dir"])
    if not key_dir.is_absolute():
        raise OwnerApprovalError("Owner key directory must be absolute")
    return obj


def validate_proposal(raw: bytes, *, project: str, expected_sha256: str) -> dict:
    """Do not sign modified, stale or differently scoped policy bytes."""
    _validate_project(project)
    if not DIGEST.fullmatch(expected_sha256):
        raise OwnerApprovalError("expected policy SHA256 must be 64 lowercase hex characters")
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise OwnerApprovalError("policy must be a JSON object")
    canonical = policy.canonical(obj)
    digest = hashlib.sha256(canonical).hexdigest()
    if digest != expected_sha256:
        raise OwnerApprovalError("policy digest differs from Owner-approved hash")
    policy.validate_shape(obj)
    if obj.get("schema_version") != policy.SCHEMA:
        raise OwnerApprovalError("unsupported policy schema")
    if obj.get("tier") not in policy.TIERS:
        raise OwnerApprovalError("invalid policy tier")
    if obj.get("projects") != [project]:
        raise OwnerApprovalError("policy must be scoped to this one project")
    try:
        expires = datetime.fromisoformat(obj["expires_at"])
    except (KeyError, TypeError, ValueError) as exc:
        raise OwnerApprovalError("invalid expiry") from exc
    now = datetime.now(timezone.utc)
    if expires.tzinfo is None or not (now < expires <= now + policy.MAX_LIFETIME):
        raise OwnerApprovalError("policy expired or exceeds the maximum 30-day duration")
    if not obj.get("allowed_path_prefixes") or not isinstance(obj["allowed_path_prefixes"], list):
        raise OwnerApprovalError("policy has no allowed paths")
    for p in obj["allowed_path_prefixes"]:
        if not isinstance(p, str) or not p or p.startswith("/") or ".." in Path(p).parts or policy._forbidden(p):
            raise OwnerApprovalError("unsafe allowed path in policy")
    return obj


def preview(obj: dict, digest: str, fingerprint: str | None = None) -> str:
    checks = obj.get("criterion_checks") or {}
    return "\n".join((
        "OWNER AUTHORIZATION — REVIEW BEFORE SIGNING",
        f"Policy SHA256 : {digest}",
        f"Policy ID     : {obj.get('policy_id')}",
        f"Project       : {', '.join(obj['projects'])}",
        f"Tier          : {obj['tier']}",
        f"Criteria hash : {obj.get('manifest_sha256')}",
        f"Allowed paths : {json.dumps(obj['allowed_path_prefixes'])}",
        f"Frozen files  : {json.dumps(sorted(obj['frozen_files']))}",
        *(f"Gate check {cid:<5}: {' '.join(argv)}" for cid, argv in sorted(checks.items())),
        f"Suite command : {' '.join(obj['suite_command']) if obj.get('suite_command') else '(none)'}",
        f"Owner key SHA256 : {fingerprint or '(not shown)'}",
        f"Max runs      : {obj['budget']['max_runs']}",
        f"Max repairs   : {obj['budget']['max_repair_attempts']}",
        f"Expires       : {obj['expires_at']}",
    ))


def sign_approved(obj: dict, *, key_dir: Path, fingerprint_sha256: str) -> dict:
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.exceptions import InvalidSignature
    private = key_dir / "owner.key"
    public = (key_dir / "owner.pub").read_bytes()
    if hashlib.sha256(public).hexdigest() != fingerprint_sha256:
        raise OwnerApprovalError("Owner public key fingerprint mismatch")
    if private.stat().st_mode & 0o077:
        raise OwnerApprovalError("Owner private key must have mode 0600")
    key = ser.load_pem_private_key(private.read_bytes(), password=None)
    if key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo) != public:
        raise OwnerApprovalError("Owner signing key mismatch")
    signed = policy.sign(obj, private.read_bytes())
    try:
        ser.load_pem_public_key(public).verify(
            __import__("base64").b64decode(signed["signature_b64"], validate=True), policy.canonical(obj)
        )
    except (InvalidSignature, ValueError) as exc:
        raise OwnerApprovalError("local Owner signature verification failed") from exc
    return signed


def _scp(src: str, dest: str) -> None:
    subprocess.run(("scp", *SSH_FLAGS, "--", src, dest), check=True, timeout=60)


def approve(project: str, expected_sha256: str, *, config_path: Path = DEFAULT_CONFIG,
            confirm=None) -> dict:
    """Exactly one Owner confirmation, one bounded project. No service-side signer."""
    project = _validate_project(project)
    if confirm is None:
        confirm = input
    cfg = load_config(config_path)
    remote = cfg["remote"]
    key_dir = Path(cfg["key_dir"])
    dest = f"{remote}:outer-loop-approval/{project}"
    with tempfile.TemporaryDirectory(prefix="outer-loop-owner-") as td:
        root = Path(td)
        unsigned = root / "policy.unsigned.json"
        signed_file = root / "policy.signed.json"
        _scp(f"{dest}/policy.unsigned.json", str(unsigned))
        obj = validate_proposal(unsigned.read_bytes(), project=project, expected_sha256=expected_sha256)
        print(preview(obj, expected_sha256, cfg["fingerprint_sha256"]), flush=True)
        # Never accept confirmation implicitly from a chat, remote process or default.
        if confirm("Type APPROVE to authorize this exact policy (anything else cancels): ").strip() != "APPROVE":
            raise OwnerApprovalError("Owner cancelled; nothing signed or uploaded")
        signed = sign_approved(obj, key_dir=key_dir, fingerprint_sha256=cfg["fingerprint_sha256"])
        signed_file.write_text(json.dumps(signed, sort_keys=True, indent=2) + "\n")
        _scp(str(key_dir / "owner.pub"), f"{dest}/owner.pub")
        _scp(str(signed_file), f"{dest}/policy.signed.json")
    return {"project": project, "policy_sha256": expected_sha256, "uploaded": True, "owner_key_sha256": cfg["fingerprint_sha256"],
            "note": "AI device must independently verify policy before activation"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    e = sub.add_parser("enroll", help="one-time enrollment on the Owner workstation")
    e.add_argument("--remote", required=True, help="SSH destination, e.g. aipc@192.168.1.14")
    e.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    e.add_argument("--key-dir", type=Path, default=DEFAULT_HOME)
    a = sub.add_parser("approve", help="explicitly approve and sign one exact project policy")
    a.add_argument("--project", required=True)
    a.add_argument("--sha256", required=True, help="canonical policy digest displayed independently to the Owner")
    a.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = ap.parse_args(argv)
    try:
        result = (enroll(args.remote, config_path=args.config, key_dir=args.key_dir)
                  if args.command == "enroll" else
                  approve(args.project, args.sha256, config_path=args.config))
    except (OwnerApprovalError, policy.PolicyDenied, OSError, subprocess.SubprocessError, ValueError) as exc:
        print(f"OWNER APPROVAL FAILED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
