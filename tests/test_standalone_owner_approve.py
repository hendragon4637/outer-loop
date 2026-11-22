"""Standalone Mac signer: no outer_loop package imports, live SSH, or real keys."""
import base64
import hashlib
import importlib.util
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

MODULE = Path(__file__).resolve().parents[1] / "tools" / "owner_approve.py"
spec = importlib.util.spec_from_file_location("owner_approve", MODULE)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def fixture(tmp_path):
    d = tmp_path / ".outer-loop-owner"
    d.mkdir(mode=0o700)
    private = Ed25519PrivateKey.generate()
    (d / "owner.key").write_bytes(private.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    os.chmod(d / "owner.key", 0o600)
    (d / "owner.pub").write_bytes(private.public_key().public_bytes(
        ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
    config = d / "approval-config.json"
    return d, config, private


def policy(**changes):
    p = dict(schema_version=tool.SCHEMA, policy_id="order-sample-v1",
             tier="autonomous_low_risk", projects=["orders-api-sample-e2e"],
             manifest_sha256="a" * 64, allowed_path_prefixes=["orders_api/", "tests/unit/"],
             frozen_files={"tests/test_frozen.py": "b" * 64},
             criterion_checks={"C01": ["python3", "tests/test_frozen.py"]},
             budget={"max_runs": 2, "max_repair_attempts": 1},
             expires_at=(datetime.now(timezone.utc) + timedelta(days=2)).isoformat())
    p.update(changes)
    return p


def digest(p):
    return hashlib.sha256(tool.canonical(p)).hexdigest()


def test_reuses_existing_key_and_persists_across_enrollments(tmp_path):
    d, cfg, _ = fixture(tmp_path)
    before = (d / "owner.key").read_bytes()
    one = tool.enroll("aipc@192.168.1.14", key_dir=d, config_path=cfg)
    two = tool.enroll("aipc@192.168.1.14", key_dir=d, config_path=cfg)
    assert one["state"] == "enrolled"
    assert two["state"] == "already_enrolled"
    assert cfg.stat().st_mode & 0o077 == 0
    assert before == (d / "owner.key").read_bytes()
    with pytest.raises(tool.ApprovalError):
        tool.enroll("aipc@other", key_dir=d, config_path=cfg)


def test_no_key_generation_on_missing_identity(tmp_path):
    d = tmp_path / ".outer-loop-owner"
    d.mkdir(mode=0o700)
    with pytest.raises(FileNotFoundError):
        tool.enroll("aipc@192.168.1.14", key_dir=d, config_path=d / "approval-config.json")
    assert not (d / "owner.key").exists()


@pytest.mark.parametrize("bad", ["-oevil", "user@host;cmd", "host", "user@host/path", "a@b c"])
def test_reject_remote_injection(bad):
    with pytest.raises(tool.ApprovalError):
        tool.valid_remote(bad)


@pytest.mark.parametrize("bad", ["../../foo", "a/b", "a;b", "-x", ""])
def test_reject_project_injection(bad):
    with pytest.raises(tool.ApprovalError):
        tool.valid_project(bad)


def test_accepts_exact_policy_and_rejects_modifications():
    p = policy()
    assert tool.validate_policy(tool.canonical(p), "orders-api-sample-e2e", digest(p)) == p
    with pytest.raises(tool.ApprovalError, match="SHA256"):
        tool.validate_policy(tool.canonical(p), "orders-api-sample-e2e", "0" * 64)
    alt = policy(projects=["orders-api-sample-e2e", "other"])
    with pytest.raises(tool.ApprovalError, match="exactly"):
        tool.validate_policy(tool.canonical(alt), "orders-api-sample-e2e", digest(alt))


def test_rejects_expiry_budget_and_forbidden_paths():
    for p in [
        policy(expires_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()),
        policy(budget={"max_runs": 0, "max_repair_attempts": 1}),
        policy(allowed_path_prefixes=[".env/"]),
        policy(criterion_checks={"C01": ["python3", "-c", "print(1)"]}),
    ]:
        with pytest.raises(tool.ApprovalError):
            tool.validate_policy(tool.canonical(p), "orders-api-sample-e2e", digest(p))


def test_cancellation_does_not_upload(tmp_path, monkeypatch):
    d, cfg, _ = fixture(tmp_path)
    tool.enroll("aipc@192.168.1.14", key_dir=d, config_path=cfg)
    p = policy()
    calls = []
    def transfer(src, dst):
        calls.append((src, dst))
        Path(dst).write_bytes(tool.canonical(p))
    monkeypatch.setattr(tool, "transfer", transfer)
    with pytest.raises(tool.ApprovalError, match="declined"):
        tool.approve("orders-api-sample-e2e", digest(p), config_path=cfg, confirm=lambda _: "no")
    assert len(calls) == 1


def test_only_public_key_and_signed_policy_uploaded(tmp_path, monkeypatch):
    d, cfg, private = fixture(tmp_path)
    tool.enroll("aipc@192.168.1.14", key_dir=d, config_path=cfg)
    p = policy()
    calls = []
    def transfer(src, dst):
        calls.append((src, dst))
        if len(calls) == 1:
            Path(dst).write_bytes(tool.canonical(p))
        elif len(calls) == 3:
            signed = json.loads(Path(src).read_text())
            assert signed["policy"] == p
            private.public_key().verify(base64.b64decode(signed["signature_b64"]), tool.canonical(p))
    monkeypatch.setattr(tool, "transfer", transfer)
    x = tool.approve("orders-api-sample-e2e", digest(p), config_path=cfg, confirm=lambda _: "APPROVE")
    assert x["status"] == "uploaded_for_independent_device_verification"
    assert len(calls) == 3
    assert calls[1][0] == str(d / "owner.pub")
    assert calls[2][1].endswith("policy.signed.json")
    assert all("owner.key" not in x for pair in calls for x in pair)


def test_mismatched_identity_blocks_signing(tmp_path):
    d, cfg, _ = fixture(tmp_path)
    tool.enroll("aipc@192.168.1.14", key_dir=d, config_path=cfg)
    (d / "owner.pub").write_bytes(b"wrong")
    with pytest.raises(tool.ApprovalError, match="match"):
        tool.approve("orders-api-sample-e2e", "a" * 64, config_path=cfg)


def test_preview_includes_frozen_checks_budget_and_fingerprint():
    view = tool.format_review(policy(), "a" * 64, "f" * 64)
    for needle in ("test_frozen.py", "C01", "Max runs: 2", "Signing key SHA256", "Allowed paths"):
        assert needle in view
