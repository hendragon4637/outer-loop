"""Owner-workstation approval: deterministic fixtures only, never a real SSH transfer."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from outer_loop import autonomy_policy_v1 as pol
from outer_loop import owner_approval_workflow_v1 as wf


def proposal(project="orders-api-sample-e2e", **kw):
    p = {
        "schema_version": pol.SCHEMA,
        "policy_id": "orders-api-sample-policy",
        "tier": "autonomous_low_risk",
        "projects": [project],
        "manifest_sha256": "a" * 64,
        "allowed_path_prefixes": ["orders_api/", "tests/unit/"],
        "frozen_files": {"tests/frozen.py": "b" * 64},
        "criterion_checks": {"C01": ["python3", "tests/frozen.py"]},
        "budget": {"max_runs": 2, "max_repair_attempts": 1},
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
    }
    p.update(kw)
    return p


def digest(obj):
    return hashlib.sha256(pol.canonical(obj)).hexdigest()


def prepare(tmp_path):
    key_dir = tmp_path / "key"
    config = key_dir / "approval-config.json"
    wf.enroll("aipc@192.168.1.14", config_path=config, key_dir=key_dir)
    return config, key_dir


def test_one_time_enrollment_reuses_existing_identity_across_calls(tmp_path):
    config, key_dir = prepare(tmp_path)
    before = (key_dir / "owner.key").read_bytes()
    assert wf.load_config(config)["remote"] == "aipc@192.168.1.14"
    with pytest.raises(wf.OwnerApprovalError, match="already enrolled"):
        wf.enroll("aipc@192.168.1.14", config_path=config, key_dir=key_dir)
    assert (key_dir / "owner.key").read_bytes() == before


def test_reject_partial_enrollment(tmp_path):
    key_dir = tmp_path / "key"
    key_dir.mkdir(mode=0o700)
    (key_dir / "owner.pub").write_text("partial")
    with pytest.raises(wf.OwnerApprovalError, match="partial"):
        wf.enroll("aipc@192.168.1.14", config_path=key_dir / "config.json", key_dir=key_dir)


@pytest.mark.parametrize("bad", ["-oProxyCommand=evil", "aipc@host;whoami", "host", "aipc@host/path", "aipc@[::1]"])
def test_reject_unsafe_remote(tmp_path, bad):
    with pytest.raises(wf.OwnerApprovalError):
        wf.enroll(bad, config_path=tmp_path / "approval.json", key_dir=tmp_path / "key")


@pytest.mark.parametrize("bad", ["../../secrets", "-foo", "a;b", "a/b", ""])
def test_reject_unsafe_project(bad):
    with pytest.raises(wf.OwnerApprovalError):
        wf.validate_proposal(b"{}", project=bad, expected_sha256="a" * 64)


def test_requires_exact_digest_and_project_scope():
    p = proposal()
    assert wf.validate_proposal(pol.canonical(p), project="orders-api-sample-e2e", expected_sha256=digest(p)) == p
    with pytest.raises(wf.OwnerApprovalError, match="digest"):
        wf.validate_proposal(pol.canonical(p), project="orders-api-sample-e2e", expected_sha256="0" * 64)
    q = proposal(projects=["orders-api-sample-e2e", "other"])
    with pytest.raises(wf.OwnerApprovalError, match="one project"):
        wf.validate_proposal(pol.canonical(q), project="orders-api-sample-e2e", expected_sha256=digest(q))


def test_expiry_and_forbidden_paths_rejected():
    p = proposal(expires_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
    with pytest.raises(wf.OwnerApprovalError, match="expired"):
        wf.validate_proposal(pol.canonical(p), project="orders-api-sample-e2e", expected_sha256=digest(p))
    p = proposal(allowed_path_prefixes=[".env/"])
    with pytest.raises(wf.OwnerApprovalError, match="unsafe"):
        wf.validate_proposal(pol.canonical(p), project="orders-api-sample-e2e", expected_sha256=digest(p))


def test_signing_uses_persistent_key_without_regeneration(tmp_path):
    config, key_dir = prepare(tmp_path)
    p1 = proposal()
    p2 = proposal(policy_id="second-policy")
    first_key = (key_dir / "owner.key").read_bytes()
    for p in [p1, p2]:
        signed = wf.sign_approved(p, key_dir=key_dir, fingerprint_sha256=wf.load_config(config)["fingerprint_sha256"])
        assert signed["policy"] == p
        from cryptography.hazmat.primitives import serialization as ser
        import base64
        pub = ser.load_pem_public_key((key_dir / "owner.pub").read_bytes())
        pub.verify(base64.b64decode(signed["signature_b64"]), pol.canonical(p))
    assert (key_dir / "owner.key").read_bytes() == first_key


def test_no_upload_when_owner_cancels(tmp_path, monkeypatch):
    config, _ = prepare(tmp_path)
    p = proposal()
    calls = []
    def fake_scp(src, dest):
        calls.append((src, dest))
        if len(calls) == 1:
            Path(dest).write_bytes(pol.canonical(p))
    monkeypatch.setattr(wf, "_scp", fake_scp)
    with pytest.raises(wf.OwnerApprovalError, match="cancelled"):
        wf.approve("orders-api-sample-e2e", digest(p), config_path=config, confirm=lambda _: "NO")
    assert len(calls) == 1


def test_approved_policy_uploads_only_public_key_and_signed_json(tmp_path, monkeypatch):
    config, key_dir = prepare(tmp_path)
    p = proposal()
    calls = []
    def fake_scp(src, dest):
        calls.append((src, dest))
        if len(calls) == 1:
            Path(dest).write_bytes(pol.canonical(p))
        if len(calls) == 3:
            packet = json.loads(Path(src).read_text())
            assert packet["policy"] == p and "signature_b64" in packet
    monkeypatch.setattr(wf, "_scp", fake_scp)
    result = wf.approve("orders-api-sample-e2e", digest(p), config_path=config, confirm=lambda _: "APPROVE")
    assert result["uploaded"] is True
    assert len(calls) == 3
    assert calls[1][0] == str(key_dir / "owner.pub")
    assert calls[2][1].endswith("/policy.signed.json")
    assert not any("owner.key" in x for pair in calls for x in pair)


def test_digest_mismatch_prevents_signature_and_upload(tmp_path, monkeypatch):
    config, _ = prepare(tmp_path)
    p = proposal()
    calls = []
    def fake_scp(src, dest):
        calls.append((src, dest))
        Path(dest).write_bytes(pol.canonical(p))
    monkeypatch.setattr(wf, "_scp", fake_scp)
    with pytest.raises(wf.OwnerApprovalError, match="digest"):
        wf.approve("orders-api-sample-e2e", "0" * 64, config_path=config, confirm=lambda _: "APPROVE")
    assert len(calls) == 1


def test_config_permission_required(tmp_path):
    config, _ = prepare(tmp_path)
    config.chmod(0o644)
    with pytest.raises(wf.OwnerApprovalError, match="0600"):
        wf.load_config(config)


def test_cli_no_implicit_consent(tmp_path, monkeypatch):
    config, _ = prepare(tmp_path)
    p = proposal()
    def fake_scp(src, dest):
        Path(dest).write_bytes(pol.canonical(p))
    monkeypatch.setattr(wf, "_scp", fake_scp)
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert wf.main(["approve", "--project", "orders-api-sample-e2e", "--sha256", digest(p), "--config", str(config)]) == 2


def test_preview_shows_gate_commands_and_owner_fingerprint(tmp_path):
    from outer_loop import owner_approval_workflow_v1 as w
    obj = {"policy_id": "p", "projects": ["x"], "tier": "autonomous_low_risk", "manifest_sha256": "a" * 64, "allowed_path_prefixes": ["inventory.py"],
           "frozen_files": {"tests/t.py": "b" * 64}, "criterion_checks": {"C01": ["python3", "-m", "unittest", "tests.t"]},
           "suite_command": ["python3", "-m", "unittest", "discover"], "budget": {"max_runs": 1, "max_repair_attempts": 0}, "expires_at": "2030-01-01T00:00:00+00:00"}
    text = w.preview(obj, "c" * 64, "d" * 64)
    assert "python3 -m unittest tests.t" in text and "python3 -m unittest discover" in text and "tests/t.py" in text and "d" * 64 in text


def test_signed_output_is_compatible_fails_closed_and_fingerprint_command_matches(tmp_path, monkeypatch, capsys):
    """Compat with autonomy_policy_v1 + fail-closed paths, using a throwaway workstation key in tmp (never the device)."""
    import copy, hashlib
    from datetime import datetime, timedelta, timezone
    from outer_loop import autonomy_owner_v1 as ao, autonomy_policy_v1 as pol, owner_approval_workflow_v1 as w
    key_dir = tmp_path / "owner"; info = w.enroll("aipc@host", config_path=tmp_path / "cfg.json", key_dir=key_dir)
    cfg = w.load_config(tmp_path / "cfg.json")
    policy = {"schema_version": pol.SCHEMA, "policy_id": "p", "tier": "autonomous_low_risk", "projects": ["x"], "manifest_sha256": "a" * 64,
              "allowed_path_prefixes": ["inventory.py"], "frozen_files": {"tests/t.py": "b" * 64}, "criterion_checks": {"C01": ["python3", "-m", "unittest", "tests.t"]},
              "budget": {"max_runs": 1, "max_repair_attempts": 0}, "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()}
    signed = w.sign_approved(policy, key_dir=key_dir, fingerprint_sha256=cfg["fingerprint_sha256"])
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE", str(key_dir / "owner.pub"))
    assert pol.load_verified(signed)["policy_id"] == "p"                                       # device-side verifier accepts the workstation signature
    forged = copy.deepcopy(signed); forged["policy"]["projects"] = ["x", "y"]
    with pytest.raises(pol.PolicyDenied, match="BAD_SIGNATURE"):
        pol.load_verified(forged)
    expired = w.sign_approved({**policy, "expires_at": (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()}, key_dir=key_dir, fingerprint_sha256=cfg["fingerprint_sha256"])
    with pytest.raises(pol.PolicyDenied, match="EXPIRED"):
        pol.load_verified(expired)
    other = tmp_path / "other"; ao.keygen(other)
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE", str(other / "owner.pub"))     # a different (self-generated) key never verifies
    with pytest.raises(pol.PolicyDenied, match="BAD_SIGNATURE"):
        pol.load_verified(signed)
    assert ao.main(["fingerprint", "--pubkey", str(key_dir / "owner.pub")]) == 0
    assert capsys.readouterr().out.strip() == info["public_fingerprint"] == hashlib.sha256((key_dir / "owner.pub").read_bytes()).hexdigest()


def test_principal_contract_and_docs_carry_the_persistent_owner_procedure():
    from pathlib import Path
    from outer_loop import principal_contract_vnext as pc
    rule = pc.principal_contract()["owner_authorization"]
    for needle in ("OWNER_APPROVAL_WORKFLOW.md", "owner_approval_workflow_v1 approve", "never run or script", "fingerprint", "fresh explicit approval"):
        assert needle in rule
    doc = (Path(__file__).resolve().parents[1] / "outer_loop" / "OWNER_APPROVAL_WORKFLOW.md").read_text()
    assert "\\`" not in doc and "autonomy_owner_v1 fingerprint" in doc                          # code fences render; device-side identity check documented
