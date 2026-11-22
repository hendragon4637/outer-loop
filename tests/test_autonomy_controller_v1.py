"""Negative-path unit tests (mocked boundaries; NOT E2E evidence)."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as ser

from outer_loop import autonomy_controller_v1 as ctl, autonomy_policy_v1 as pol
from outer_loop import autonomous_preflight_v1 as pre, role_receipts_v1 as rr

MANIFEST = "c" * 64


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
         "projects": ["smoke"], "manifest_sha256": MANIFEST, "run_id": "run-1", "head_sha": "a" * 40, "allowed_path_prefixes": ["inventory.py", "tests/"],
         "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
    p.update(over)
    return p


def _auth(signed, **kw):
    args = dict(project_id="smoke", manifest_sha256=MANIFEST, run_id="run-1", head_sha="a" * 40, changed_paths=["inventory.py"])
    args.update(kw)
    return pol.authorize_merge(signed, **args)


def test_valid_policy_authorizes(keys):
    assert _auth(pol.sign(_policy(), keys))["tier"] == "autonomous_low_risk"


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
    ({"tier": "protected"}, {}, "TIER_NOT_AUTONOMOUS"),
    ({}, {"manifest_sha256": "d" * 64}, "MANIFEST_MISMATCH"),  # A08
    ({}, {"project_id": "prod"}, "PROJECT_NOT_ALLOWED"),
    ({}, {"changed_paths": ["outer_loop/x.py"]}, "FORBIDDEN_PATH"),
    ({}, {"changed_paths": ["tests/app/deploy/x.sh"]}, "FORBIDDEN_PATH"),  # nested forbidden segment
    ({}, {"changed_paths": ["tests/.env.local"]}, "FORBIDDEN_PATH"),
    ({}, {"changed_paths": [".outer_loop/gate.json"]}, "FORBIDDEN_PATH"),
    ({}, {"run_id": "run-2"}, "RUN_OR_SHA_MISMATCH"),  # replay on another run
    ({}, {"head_sha": "b" * 40}, "RUN_OR_SHA_MISMATCH"),  # stale/swapped SHA (A07)
    ({"allowed_path_prefixes": ["tests"]}, {"changed_paths": ["tests_evil/x.py"]}, "PATH_OUT_OF_SCOPE"),
    ({"allowed_path_prefixes": [""]}, {"changed_paths": ["anything.py"]}, "PATH_OUT_OF_SCOPE"),
    ({"expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()}, {}, "LIFETIME_TOO_LONG"),
    ({}, {"changed_paths": [".github/workflows/a.yml"]}, "FORBIDDEN_PATH"),
    ({}, {"changed_paths": ["README.md"]}, "PATH_OUT_OF_SCOPE"),
    ({}, {"changed_paths": ["../etc/passwd"]}, "PATH_ESCAPE"),
    ({}, {"changed_paths": []}, "SCOPE_EMPTY"),
    ({"expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()}, {}, "EXPIRED"),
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


def test_merge_policy_on_without_policy_denies(monkeypatch, tmp_path):
    import subprocess
    subprocess.run(["git", "init", "-q", "-b", "master", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "i"], check=True)
    monkeypatch.setenv(ctl.MERGE_FLAG, "1")
    monkeypatch.delenv("OUTER_LOOP_AUTONOMY_POLICY_FILE", raising=False)
    with pytest.raises(pol.PolicyDenied):
        ctl.require_merge_policy({"worktree_path": str(tmp_path), "project_id": "smoke", "task_spec": {}, "run_branch": "master", "run_number": 1}, tmp_path)


def test_admission_preflight_typed_error_and_flag_off(monkeypatch):
    monkeypatch.delenv("OUTER_LOOP_AUTONOMY_ADMISSION_PREFLIGHT", raising=False)
    pre.require_ready_for_admission()  # OFF: legacy
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_ADMISSION_PREFLIGHT", "1")
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(pre.InfraPrecheck, match="MISSING_EXECUTABLE"):
        pre.require_ready_for_admission()


def _repo(tmp_path):
    import subprocess
    def g(*a): return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.email=a@b", "-c", "user.name=a", *a], check=True, capture_output=True, text=True).stdout.strip()
    g("init", "-q", "-b", "master"); (tmp_path / "outer_loop").mkdir(); (tmp_path / "outer_loop/x.py").write_text("1")
    g("add", "."); g("commit", "-qm", "i"); g("checkout", "-qb", "run-1")
    return g


def _state(tmp_path, g):
    st = {"worktree_path": str(tmp_path), "project_id": "smoke", "task_spec": {"a": 1}, "run_branch": "run-1", "run_number": 1}
    return st


def _signed(keys, monkeypatch, tmp_path, g, st):
    pf = tmp_path.parent / (tmp_path.name + "-policy.json")
    pf.write_text(json.dumps(pol.sign(_policy(manifest_sha256=ctl.manifest_sha256(st["task_spec"]), head_sha=g("rev-parse", "HEAD")), keys)))
    monkeypatch.setenv(ctl.MERGE_FLAG, "1"); monkeypatch.setenv("OUTER_LOOP_AUTONOMY_POLICY_FILE", str(pf))


def test_real_git_authorizes_in_scope_and_returns_sha(keys, monkeypatch, tmp_path):
    g = _repo(tmp_path); (tmp_path / "inventory.py").write_text("x"); g("add", "."); g("commit", "-qm", "c")
    st = _state(tmp_path, g); _signed(keys, monkeypatch, tmp_path, g, st)
    assert ctl.require_merge_policy(st, tmp_path.parent)["head_sha"] == g("rev-parse", "HEAD")


def test_real_git_rename_cannot_hide_forbidden_deletion(keys, monkeypatch, tmp_path):
    g = _repo(tmp_path); (tmp_path / "tests").mkdir(); g("mv", "outer_loop/x.py", "tests/x.py"); g("commit", "-qm", "mv")
    st = _state(tmp_path, g); _signed(keys, monkeypatch, tmp_path, g, st)
    with pytest.raises(pol.PolicyDenied, match="FORBIDDEN_PATH"):
        ctl.require_merge_policy(st, tmp_path.parent)


def test_real_git_symlink_denied(keys, monkeypatch, tmp_path):
    g = _repo(tmp_path); (tmp_path / "tests").mkdir(); (tmp_path / "tests/l").symlink_to("../outer_loop"); g("add", "."); g("commit", "-qm", "l")
    st = _state(tmp_path, g); _signed(keys, monkeypatch, tmp_path, g, st)
    with pytest.raises(pol.PolicyDenied, match="SYMLINK"):
        ctl.require_merge_policy(st, tmp_path.parent)


def test_stale_claim_reclaimed_fresh_claim_not(tmp_path):
    from contextlib import closing
    key = ("p", "r", "j", "a" * 40)
    with closing(ctl._db(tmp_path)) as c:
        assert ctl._claim(c, key, "handoff")
        assert not ctl._claim(c, key, "handoff")  # fresh: duplicate
        c.execute("UPDATE ledger SET at=at-?", (ctl.CLAIM_LEASE_S + 1,))
        assert ctl._claim(c, key, "handoff")  # lapsed lease: exactly one reclaimer
        assert not ctl._claim(c, key, "handoff")


def test_subagent_result_cannot_mark_spawn_complete(tmp_path):
    f = tmp_path / "e.jsonl"
    f.write_text("\n".join(json.dumps(l) for l in [
        {"message": {"content": [{"type": "tool_use", "id": "t0", "name": "Task", "input": {"subagent_type": "builder"}}]}},
        {"parent_tool_use_id": "t0", "message": {"content": [{"type": "tool_result", "tool_use_id": "t0"}]}}]))
    assert rr.summarize(f)["roles"] == {}
