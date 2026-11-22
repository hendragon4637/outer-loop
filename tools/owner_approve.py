#!/usr/bin/env python3
"""Standalone Owner policy authorization for macOS. No outer_loop imports or repo checkout.

Requires Python 3.11+, cryptography, OpenSSH scp, and the EXISTING Owner keys:
  ~/.outer-loop-owner/owner.key
  ~/.outer-loop-owner/owner.pub

One-time setup: python3 owner_approve.py enroll --remote aipc@192.168.1.14
Each project:    python3 owner_approve.py approve --project NAME --sha256 CANONICAL_SHA256

This program intentionally does not generate keys, implement an unattended signer,
or authorize based on a model/Plannotator assertion. The human reviews the exact
policy and must type APPROVE. Keys never leave the Mac; scp sends public data only.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

OWNER_DIR = Path.home() / ".outer-loop-owner"
CONFIG_PATH = OWNER_DIR / "approval-config.json"
PROJECT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
REMOTE_RE = re.compile(r"^[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")
SCHEMA = "outer-loop-autonomy-policy.v2"
TIERS = {"experimental", "autonomous_low_risk", "protected"}
FORBIDDEN = {".outer_loop", ".github", ".gitea", "deploy", "secrets",
             "outer_loop", "ops", ".gitattributes"}
SSH_OPTIONS = ("-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes")
EXPECTED_PREVIOUS_FINGERPRINT = "47b5ddf0997641d91f69380094ce142760e88614a4b354024a0df6a4af393ced"


class ApprovalError(ValueError):
    pass


def canonical(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def valid_project(project: str) -> str:
    if not PROJECT_RE.fullmatch(project):
        raise ApprovalError("invalid project ID")
    return project


def valid_remote(remote: str) -> str:
    if not REMOTE_RE.fullmatch(remote):
        raise ApprovalError("invalid SSH remote: expected user@host")
    return remote


def load_keys(key_dir: Path = OWNER_DIR):
    key_dir = key_dir.expanduser()
    if key_dir.is_symlink() or (key_dir.stat().st_mode & 0o077):
        raise ApprovalError("Owner directory must not be symlinked or accessible to other users")
    private_path, public_path = key_dir / "owner.key", key_dir / "owner.pub"
    if private_path.is_symlink() or public_path.is_symlink():
        raise ApprovalError("Owner keys must not be symlinks")
    if stat.S_IMODE(private_path.stat().st_mode) & 0o077:
        raise ApprovalError("owner.key must be private (mode 0600)")
    private = serialization.load_pem_private_key(private_path.read_bytes(), password=None)
    if not isinstance(private, Ed25519PrivateKey):
        raise ApprovalError("Owner key must be Ed25519")
    public = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    if public != public_path.read_bytes():
        raise ApprovalError("Owner private/public keys do not match")
    return private, public, hashlib.sha256(public).hexdigest()


def enroll(remote: str, *, key_dir: Path = OWNER_DIR, config_path: Path = CONFIG_PATH) -> dict:
    """One-time: register existing identity, never generate or rotate a key."""
    remote = valid_remote(remote)
    _, _, fingerprint = load_keys(key_dir)
    config_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if config_path.exists():
        cfg = read_config(config_path)
        if cfg["remote"] != remote or cfg["fingerprint_sha256"] != fingerprint:
            raise ApprovalError("existing enrollment differs; refusing silent re-enrollment")
        return {"state": "already_enrolled", "fingerprint_sha256": fingerprint}
    cfg = {"version": 1, "remote": remote, "key_dir": str(key_dir.expanduser().resolve()),
           "fingerprint_sha256": fingerprint}
    fd = os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, sort_keys=True, indent=2)
        f.write("\n")
    return {"state": "enrolled", "fingerprint_sha256": fingerprint}


def read_config(path: Path = CONFIG_PATH) -> dict:
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise ApprovalError("enrollment config must be a private regular file (0600)")
    cfg = json.loads(path.read_text())
    if not isinstance(cfg, dict) or set(cfg) != {"version", "remote", "key_dir", "fingerprint_sha256"} or cfg["version"] != 1:
        raise ApprovalError("invalid enrollment configuration")
    valid_remote(cfg["remote"])
    if not HEX64.fullmatch(str(cfg["fingerprint_sha256"])):
        raise ApprovalError("invalid enrolled fingerprint")
    if not Path(cfg["key_dir"]).is_absolute():
        raise ApprovalError("invalid key directory")
    return cfg


def validate_policy(raw: bytes, project: str, expected_sha: str, *, now=None) -> dict:
    valid_project(project)
    if not HEX64.fullmatch(expected_sha):
        raise ApprovalError("expected SHA256 must be lowercase 64-digit hex")
    obj = json.loads(raw)
    if not isinstance(obj, dict) or hashlib.sha256(canonical(obj)).hexdigest() != expected_sha:
        raise ApprovalError("policy SHA256 differs from the independently approved value")
    if obj.get("schema_version") != SCHEMA or obj.get("tier") not in TIERS:
        raise ApprovalError("unsupported policy schema or tier")
    if obj.get("projects") != [project]:
        raise ApprovalError("policy must name exactly the approved project")
    if not HEX64.fullmatch(str(obj.get("manifest_sha256", ""))):
        raise ApprovalError("missing criteria manifest hash")
    budget = obj.get("budget")
    if not isinstance(budget, dict):
        raise ApprovalError("missing budget")
    for key in ("max_runs", "max_repair_attempts"):
        value = budget.get(key)
        if type(value) is not int or not 0 <= value <= 20:
            raise ApprovalError(f"invalid budget.{key}")
    if budget["max_runs"] < 1:
        raise ApprovalError("max_runs must be positive")
    frozen = obj.get("frozen_files")
    checks = obj.get("criterion_checks")
    if not isinstance(frozen, dict) or not frozen or any(
        not isinstance(k, str) or not HEX64.fullmatch(str(v)) for k, v in frozen.items()
    ):
        raise ApprovalError("invalid frozen files")
    if not isinstance(checks, dict) or not checks:
        raise ApprovalError("missing gate checks")
    for cid, argv in checks.items():
        if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
            raise ApprovalError(f"invalid gate check {cid}")
        joined = " ".join(argv)
        if not any(path in joined or path.removesuffix(".py").replace("/", ".") in joined for path in frozen):
            raise ApprovalError(f"check {cid} does not execute a frozen file")
    allowed = obj.get("allowed_path_prefixes")
    if not isinstance(allowed, list) or not allowed:
        raise ApprovalError("missing allowed paths")
    for path in [*allowed, *frozen]:
        if not isinstance(path, str) or not path or path.startswith("/"):
            raise ApprovalError("invalid project path")
        bits = PurePosixPath(path).parts
        if ".." in bits or any(p in FORBIDDEN or p.startswith(".env") or p == ".gitlab-ci.yml" for p in bits):
            raise ApprovalError("forbidden project path")
    try:
        expiry = datetime.fromisoformat(obj["expires_at"])
    except (TypeError, ValueError, KeyError) as exc:
        raise ApprovalError("invalid policy expiry") from exc
    now = now or datetime.now(timezone.utc)
    if expiry.tzinfo is None or not now < expiry <= now + timedelta(days=30):
        raise ApprovalError("policy expired or lifetime exceeds 30 days")
    return obj


def format_review(obj: dict, digest: str, fingerprint: str) -> str:
    budget = obj["budget"]
    parts = [
        "OWNER AUTHORIZATION — REVIEW THE EXACT POLICY BEFORE SIGNING",
        f"Policy SHA256: {digest}",
        f"Signing key SHA256: {fingerprint}",
        f"Policy ID: {obj.get('policy_id')}",
        f"Project: {obj['projects'][0]}",
        f"Tier: {obj['tier']}",
        f"Manifest SHA256: {obj['manifest_sha256']}",
        f"Allowed paths: {json.dumps(obj['allowed_path_prefixes'])}",
        f"Frozen files and hashes: {json.dumps(obj['frozen_files'], sort_keys=True)}",
        f"Max runs: {budget['max_runs']}; max repairs: {budget['max_repair_attempts']}",
        f"Expiry: {obj['expires_at']}",
        f"Suite command: {json.dumps(obj.get('suite_command', '(none)'))}",
        "Criterion checks:",
    ]
    parts += [f"  {cid}: {json.dumps(cmd)}" for cid, cmd in sorted(obj["criterion_checks"].items())]
    return "\n".join(parts)


def transfer(src: str, dst: str) -> None:
    subprocess.run(("scp", *SSH_OPTIONS, "--", src, dst), check=True, timeout=90)


def approve(project: str, sha256: str, *, config_path: Path = CONFIG_PATH, confirm=None) -> dict:
    valid_project(project)
    cfg = read_config(config_path)
    key_dir = Path(cfg["key_dir"])
    private, public, fingerprint = load_keys(key_dir)
    if cfg["fingerprint_sha256"] != fingerprint:
        raise ApprovalError("configured key fingerprint mismatch")
    remote = valid_remote(cfg["remote"])
    if confirm is None:
        confirm = input
    base = f"{remote}:outer-loop-approval/{project}/"
    with tempfile.TemporaryDirectory(prefix="outer-loop-approval-") as td:
        tmp = Path(td)
        source = tmp / "policy.unsigned.json"
        signed_path = tmp / "policy.signed.json"
        transfer(base + "policy.unsigned.json", str(source))
        obj = validate_policy(source.read_bytes(), project, sha256)
        print(format_review(obj, sha256, fingerprint), flush=True)
        if confirm("Type APPROVE to authorize exactly this policy: ").strip() != "APPROVE":
            raise ApprovalError("Owner declined; no signature uploaded")
        sig = private.sign(canonical(obj))
        signed = {"policy": obj, "signature_b64": base64.b64encode(sig).decode("ascii")}
        private.public_key().verify(base64.b64decode(signed["signature_b64"]), canonical(obj))
        signed_path.write_text(json.dumps(signed, indent=2, sort_keys=True) + "\n")
        os.chmod(signed_path, 0o600)
        transfer(str(key_dir / "owner.pub"), base + "owner.pub")
        transfer(str(signed_path), base + "policy.signed.json")
    return {"project": project, "policy_sha256": sha256, "owner_fingerprint_sha256": fingerprint,
            "status": "uploaded_for_independent_device_verification"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    e = sub.add_parser("enroll", help="register an EXISTING Owner key (only once)")
    e.add_argument("--remote", required=True)
    a = sub.add_parser("approve", help="sign one independently approved policy")
    a.add_argument("--project", required=True)
    a.add_argument("--sha256", required=True)
    args = ap.parse_args(argv)
    try:
        outcome = enroll(args.remote) if args.command == "enroll" else approve(args.project, args.sha256)
        print(json.dumps(outcome, indent=2, sort_keys=True))
        return 0
    except (ApprovalError, OSError, json.JSONDecodeError, subprocess.SubprocessError, ValueError) as exc:
        print(f"OWNER AUTHORIZATION FAILED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
