"""Negative-path unit tests (mocked boundaries; NOT E2E evidence)."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as ser

from outer_loop import autonomy_controller_v1 as ctl, autonomy_policy_v1 as pol
from outer_loop import autonomous_preflight_v1 as pre, role_receipts_v1 as rr

MANIFEST = "c" * 64
H = "d" * 64


@pytest.fixture
def keys(tmp_path, monkeypatch):
    priv = Ed25519PrivateKey.generate()
    pem = priv.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    pub = tmp_path / "owner.pub"
    pub.write_bytes(priv.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE", str(pub))
    return pem


def _policy(**over):
    p = {"schema_version": pol.SCHEMA, "policy_id": "p1", "tier": "autonomous_low_risk",
         "projects": ["smoke"], "manifest_sha256": MANIFEST, "allowed_path_prefixes": ["inventory.py", "tests/"],
         "frozen_files": {"tests/test_x.py": H}, "criterion_checks": {"C01": ["python3", "-m", "unittest", "tests.test_x"]},
         "budget": {"max_runs": 2, "max_repair_attempts": 1},
         "expires_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()}
    p.update(over)
    return p


def _auth(signed, **kw):
    args = dict(project_id="smoke", manifest_sha256=MANIFEST, changed_paths=["inventory.py"])
    args.update(kw)
    return pol.authorize_merge(signed, **args)


def test_valid_policy_authorizes_class_of_work_without_naming_a_sha(keys):
    out = _auth(pol.sign(_policy(), keys))
    assert out["tier"] == "autonomous_low_risk" and "head_sha" not in out["policy"]  # advance authorization, no per-SHA signing


def test_protected_tier_authorizes_scope_but_is_not_gate_eligible(keys):
    assert _auth(pol.sign(_policy(tier="protected"), keys))["tier"] == "protected"


@pytest.mark.parametrize("signed", [None, {}, {"policy": {}}])
def test_a12_no_policy_denied(keys, signed):
    with pytest.raises(pol.PolicyDenied):
        _auth(signed)


def test_forged_signature_denied(keys):
    signed = pol.sign(_policy(), keys)
    signed["policy"]["projects"] = ["smoke", "other"]
    with pytest.raises(pol.PolicyDenied, match="BAD_SIGNATURE"):
        _auth(signed)


def test_other_owner_key_denied(keys):
    evil = Ed25519PrivateKey.generate().private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    with pytest.raises(pol.PolicyDenied, match="BAD_SIGNATURE"):
        _auth(pol.sign(_policy(), evil))


@pytest.mark.parametrize("over,kw,code", [
    ({"tier": "experimental"}, {}, "TIER_NOT_AUTONOMOUS"),
    ({}, {"manifest_sha256": "e" * 64}, "MANIFEST_MISMATCH"),  # A08
    ({}, {"project_id": "prod"}, "PROJECT_NOT_ALLOWED"),
    ({}, {"changed_paths": ["outer_loop/x.py"]}, "FORBIDDEN_PATH"),
    ({}, {"changed_paths": ["tests/app/deploy/x.sh"]}, "FORBIDDEN_PATH"),
    ({}, {"changed_paths": ["tests/.env.local"]}, "FORBIDDEN_PATH"),
    ({}, {"changed_paths": [".outer_loop/gate.json"]}, "FORBIDDEN_PATH"),
    ({}, {"changed_paths": ["tests/test_x.py"]}, "FROZEN_FILE_MODIFIED"),
    ({}, {"changed_paths": ["README.md"]}, "PATH_OUT_OF_SCOPE"),
    ({}, {"changed_paths": ["../etc/passwd"]}, "PATH_ESCAPE"),
    ({}, {"changed_paths": []}, "SCOPE_EMPTY"),
    ({"allowed_path_prefixes": ["tests"]}, {"changed_paths": ["tests_evil/x.py"]}, "PATH_OUT_OF_SCOPE"),
    ({"allowed_path_prefixes": [""]}, {"changed_paths": ["anything.py"]}, "PATH_OUT_OF_SCOPE"),
    ({"expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()}, {}, "EXPIRED"),
    ({"expires_at": (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()}, {}, "LIFETIME_TOO_LONG"),
    ({"criterion_checks": {}}, {}, "BAD_POLICY"),
    ({"budget": {"max_runs": 0, "max_repair_attempts": 1}}, {}, "BAD_POLICY"),
    ({"frozen_files": {"tests/test_x.py": "nothex"}}, {}, "BAD_POLICY"),
    ({"frozen_files": {}}, {}, "BAD_POLICY"),
    ({"criterion_checks": {"C01": ["python3", "-c", "print(1)"]}}, {}, "BAD_POLICY"),
    ({"schema_version": "outer-loop-autonomy-policy.v1"}, {}, "BAD_SCHEMA"),
])
def test_policy_denials(keys, over, kw, code):
    with pytest.raises(pol.PolicyDenied, match=code):
        _auth(pol.sign(_policy(**over), keys), **kw)


def test_no_owner_key_configured_denied(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE", raising=False)
    with pytest.raises(pol.PolicyDenied, match="NO_OWNER_KEY"):
        pol.load_verified({"policy": _policy(), "signature_b64": "AA=="})


def _events(path, subs, extra=None):
    lines = []
    for i, (kind, tools) in enumerate(subs):
        tid = f"t{i}"
        lines.append({"message": {"content": [{"type": "tool_use", "id": tid, "name": "Task", "input": {"subagent_type": kind}}]}})
        for t in tools:
            lines.append({"parent_tool_use_id": tid, "message": {"content": [{"type": "tool_use", "id": "x" + t, "name": t}]}})
        lines.append({"message": {"content": [{"type": "tool_result", "tool_use_id": tid}]}})
    path.write_text("\n".join(json.dumps(l) for l in lines))


def test_roles_verified_only_from_real_events(tmp_path):
    f = tmp_path / "e.jsonl"
    _events(f, [("builder", ["Edit"]), ("tester", ["Bash"]), ("code-reviewer", ["Read"])])
    assert rr.summarize(f)["status"] == "VERIFIED"


def test_a04_prompt_only_is_unverified(tmp_path):
    f = tmp_path / "e.jsonl"
    f.write_text(json.dumps({"message": {"content": [{"type": "text", "text": "I used a Builder, Tester and Reviewer"}]}}))
    assert rr.summarize(f)["status"] == "UNVERIFIED"


def test_readonly_role_that_wrote_is_violation(tmp_path):
    f = tmp_path / "e.jsonl"
    _events(f, [("builder", ["Edit"]), ("tester", ["Bash"]), ("reviewer", ["Edit"])])
    out = rr.summarize(f)
    assert out["status"] == "UNVERIFIED" and out["violations"]


def test_missing_log_unverified(tmp_path):
    assert rr.summarize(tmp_path / "none")["status"] == "UNVERIFIED"


def test_controller_off_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv(ctl.FLAG, raising=False)
    assert ctl.step(tmp_path, "j", gate_evidence_ref="a", approval_ref="b", evidence_manifest_sha256="0" * 64,
                    authenticated_builder="x", workflow_receipt={"a": 1})["status"] == "DISABLED"


def test_controller_requires_strict(monkeypatch, tmp_path):
    monkeypatch.setenv(ctl.FLAG, "1")
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    assert ctl.step(tmp_path, "j", gate_evidence_ref="a", approval_ref="b", evidence_manifest_sha256="0" * 64,
                    authenticated_builder="x", workflow_receipt={"a": 1})["code"] == "STRICT_REQUIRED"


def _ready(monkeypatch, tmp_path, status="SELF_EVALUATED_PASS"):
    monkeypatch.setenv(ctl.FLAG, "1")
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(ctl.lifecycle, "inspect_handoff", lambda *a: {
        "can_handoff": True, "blockers": [], "commit_sha": "a" * 40,
        "executor_self_evaluated": status == "SELF_EVALUATED_PASS"})
    monkeypatch.setattr(ctl.lifecycle.jobstore, "get", lambda *a: {"args": {"project_id": "smoke", "run_id": "run-1"}})
    ev = tmp_path / "executor-evidence" / "smoke" / "run-1" / "raw"
    ev.mkdir(parents=True)
    return ev / "claude-events.jsonl"


KW = dict(gate_evidence_ref="a", approval_ref="b", evidence_manifest_sha256="0" * 64,
          authenticated_builder="x", workflow_receipt={"a": 1})


def test_a03_incomplete_executor_blocked(monkeypatch, tmp_path):
    _ready(monkeypatch, tmp_path, status="INCOMPLETE")
    assert ctl.step(tmp_path, "j", **KW)["code"] == "EXECUTOR_NOT_PASSING"


def test_self_pass_without_role_events_blocked(monkeypatch, tmp_path):
    _ready(monkeypatch, tmp_path)
    assert ctl.step(tmp_path, "j", **KW)["code"] == "ROLES_UNVERIFIED"
    assert ctl.ledger_rows(tmp_path) == []  # nothing claimed


def test_a06_a15_duplicate_handoff_runs_once(monkeypatch, tmp_path):
    log = _ready(monkeypatch, tmp_path)
    _events(log, [("builder", ["Edit"]), ("tester", ["Bash"]), ("reviewer", ["Read"])])
    calls = []
    monkeypatch.setattr(ctl.lifecycle, "handoff", lambda *a, **k: calls.append(1) or {"status": "SUBMITTED"})
    assert ctl.step(tmp_path, "j", **KW)["status"] == "SUBMITTED"
    assert ctl.step(tmp_path, "j", **KW)["status"] == "DUPLICATE"  # also holds across restart: ledger is on disk
    assert len(calls) == 1


def test_rejected_handoff_is_recorded_not_retried_silently(monkeypatch, tmp_path):
    log = _ready(monkeypatch, tmp_path)
    _events(log, [("builder", ["Edit"]), ("tester", ["Bash"]), ("reviewer", ["Read"])])
    def boom(*a, **k): raise ValueError("strict builder submission rejected")
    monkeypatch.setattr(ctl.lifecycle, "handoff", boom)
    assert ctl.step(tmp_path, "j", **KW)["code"] == "HANDOFF_REJECTED"
    assert ctl.ledger_rows(tmp_path)[0]["state"] == "BLOCKED"


def test_merge_policy_flag_off_is_noop(monkeypatch):
    monkeypatch.delenv(ctl.MERGE_FLAG, raising=False)
    assert ctl.require_merge_policy({}, ".") is None


def test_admission_preflight_typed_error_and_flag_off(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_AUTONOMY_ADMISSION_PREFLIGHT", raising=False)
    pre.require_ready_for_admission()  # OFF: legacy
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_ADMISSION_PREFLIGHT", "1")
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(pre.InfraPrecheck, match="MISSING_EXECUTABLE"):
        pre.require_ready_for_admission()
