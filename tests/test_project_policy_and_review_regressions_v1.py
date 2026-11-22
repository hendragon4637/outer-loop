"""Per-project policy registry and immutable internal-review regression proposals."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as ser

from outer_loop import autonomy_policy_v1 as pol, autonomy_policy_store_v1 as store
from outer_loop import autonomy_controller_v1 as ctl, review_regression_candidates_v1 as regression


@pytest.fixture
def keys(tmp_path, monkeypatch):
    k = Ed25519PrivateKey.generate()
    priv = k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    pub = tmp_path / "owner.pub"
    pub.write_bytes(k.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE", str(pub))
    return priv


def policy(project):
    return {
        "schema_version": pol.SCHEMA, "policy_id": project + "-policy",
        "tier": "autonomous_low_risk", "projects": [project],
        "manifest_sha256": "a" * 64,
        "allowed_path_prefixes": ["app/"],
        "frozen_files": {"tests/frozen.py": "b" * 64},
        "criterion_checks": {"C01": ["python3", "tests/frozen.py"]},
        "budget": {"max_runs": 2, "max_repair_attempts": 1},
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
    }


def write_policy(root, project, private, payload=None):
    dest = root / project
    dest.mkdir(parents=True)
    (dest / "policy.signed.json").write_text(json.dumps(pol.sign(payload or policy(project), private)))


def test_multi_project_directory_signed_policy_and_isolation(tmp_path, keys, monkeypatch):
    root = tmp_path / "signed-policies"
    write_policy(root, "alpha", keys)
    write_policy(root, "beta", keys)
    monkeypatch.setenv(store.POLICY_DIR_ENV, str(root))
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_POLICY_FILE", str(tmp_path / "stale-legacy"))
    for project in ("alpha", "beta"):
        envelope, loaded = store.for_project(project)
        assert loaded["projects"] == [project]
        assert pol.authorize_merge(envelope, project_id=project, manifest_sha256="a" * 64,
                                   changed_paths=["app/main.py"])["policy_id"] == project + "-policy"
    with pytest.raises(pol.PolicyDenied, match="NO_POLICY"):
        store.for_project("gamma")
    with pytest.raises(pol.PolicyDenied, match="BAD_PROJECT"):
        store.for_project("../alpha")


def test_invalid_policy_in_one_directory_does_not_authorize_another(tmp_path, keys, monkeypatch):
    root = tmp_path / "signed-policies"
    write_policy(root, "alpha", keys)
    write_policy(root, "beta", keys)
    (root / "beta" / "policy.signed.json").write_text('{"policy":{},"signature_b64":"AAAA"}')
    monkeypatch.setenv(store.POLICY_DIR_ENV, str(root))
    assert store.for_project("alpha")[1]["projects"] == ["alpha"]
    with pytest.raises(pol.PolicyDenied):
        store.for_project("beta")


def test_cross_project_policy_and_symlink_rejected(tmp_path, keys):
    root = tmp_path / "signed-policies"
    write_policy(root, "alpha", keys, policy("beta"))
    with pytest.raises(pol.PolicyDenied, match="PROJECT_NOT_ALLOWED"):
        store.for_project("alpha", directory=root)
    (root / "alpha" / "policy.signed.json").unlink()
    (root / "alpha" / "policy.signed.json").symlink_to(tmp_path / "outside")
    with pytest.raises(pol.PolicyDenied, match="POLICY_PATH_UNSAFE"):
        store.for_project("alpha", directory=root)


def test_legacy_fallback_when_directory_not_configured(tmp_path, keys, monkeypatch):
    monkeypatch.delenv(store.POLICY_DIR_ENV, raising=False)
    f = tmp_path / "policy.signed.json"
    f.write_text(json.dumps(pol.sign(policy("alpha"), keys)))
    monkeypatch.setenv("OUTER_LOOP_AUTONOMY_POLICY_FILE", str(f))
    assert store.for_project("alpha")[1]["policy_id"] == "alpha-policy"
    with pytest.raises(pol.PolicyDenied, match="PROJECT_NOT_ALLOWED"):
        store.for_project("beta")


def test_expired_policy_blocked(tmp_path, keys):
    root = tmp_path / "p"
    p = policy("alpha")
    p["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=2)).isoformat()
    write_policy(root, "alpha", keys, p)
    with pytest.raises(pol.PolicyDenied, match="EXPIRED"):
        store.for_project("alpha", directory=root)


def test_orphan_recovery_does_not_touch_unapproved_projects(tmp_path):
    from outer_loop import autonomy_daemon_v1 as dm
    base = tmp_path
    with ctl._db(base) as conn:
        conn.execute("INSERT INTO ledger VALUES(?,?,?,?,?,?,?,?)",
                     ("unapproved", "run-1-a1", "-", "-", "attempt", "CLAIMED",
                      json.dumps({"template_job": "nonexistent", "target": "run-1", "note": "x"}), 0))
    assert dm._recover_orphans(base, lambda *a, **k: (_ for _ in ()).throw(AssertionError("unauthorized enqueue")),
                                authorized_projects={"approved"}) == []


def test_review_candidate_provenance_dedup_and_no_promotion(tmp_path):
    base = tmp_path
    evidence = base / "executor-evidence" / "inv-001" / "run-1" / "raw"
    evidence.mkdir(parents=True)
    (evidence / "review.json").write_text('{"error":"overflow raised on huge reservation id"}')
    kw = dict(project_id="inv-001", run_id="run-1", commit_sha="a" * 40,
              evidence_path="raw/review.json", finding_code="RESERVATION_OVERFLOW",
              summary="A 30-digit reservation suffix raises OverflowError during parsing.",
              proposed_test="Add a test asserting huge reservation IDs return a deterministic validation error.")
    one = regression.record(base, **kw)
    two = regression.record(base, **kw)
    assert not one["duplicate"] and two["duplicate"]
    assert one["independent_review_verified"] is False
    assert one["regression_test_created"] is False
    assert one["auto_promotion"] is False
    files = list((base / ".autonomy" / "review-regression-candidates" / "inv-001").glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text())["candidate_id"] == one["candidate_id"]


def test_review_candidate_conflict_and_escape_fail_closed(tmp_path):
    evidence = tmp_path / "executor-evidence" / "inv-001" / "run-1"
    evidence.mkdir(parents=True)
    (evidence / "review.txt").write_text("provenance")
    kw = dict(project_id="inv-001", run_id="run-1", commit_sha="a" * 40, evidence_path="review.txt",
              finding_code="RES_OVERFLOW", summary="Review identified an integer overflow.",
              proposed_test="Add an integer overflow regression test.")
    regression.record(tmp_path, **kw)
    with pytest.raises(ValueError, match="conflict"):
        regression.record(tmp_path, **{**kw, "summary": "Different claim for identical immutable identity."})
    with pytest.raises(ValueError):
        regression.record(tmp_path, **{**kw, "evidence_path": "../../.env"})
    with pytest.raises(ValueError):
        regression.record(tmp_path, **{**kw, "summary": "github_pat_abcdefghijklmno"})
    (evidence / "link").symlink_to(tmp_path / "escape")
    with pytest.raises(ValueError):
        regression.record(tmp_path, **{**kw, "evidence_path": "link"})


def test_review_candidates_are_untrusted_not_fies_independent_findings(tmp_path):
    from outer_loop import learning_evidence
    evidence = tmp_path / "executor-evidence" / "inv-001" / "run-1"
    evidence.mkdir(parents=True)
    (evidence / "review.txt").write_text("Internal reviewer observation")
    result = regression.record(tmp_path, project_id="inv-001", run_id="run-1",
                               commit_sha="a" * 40, evidence_path="review.txt",
                               finding_code="R_OVERFLOW", summary="Observed an integer overflow in review.",
                               proposed_test="Propose a boundary-value test for a large identifier.")
    assert result["learning_eligibility"] == "pending_independent_review"
    assert learning_evidence.ELIGIBILITY_POLICY["candidate_requires_independent_review"] is True

def test_review_candidate_rejects_symlinked_evidence_directory(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "review.txt").write_text("a purported internal review finding")
    evidence = tmp_path / "executor-evidence" / "inv-001"
    evidence.mkdir(parents=True)
    (evidence / "run-1").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlinked evidence"):
        regression.record(tmp_path, project_id="inv-001", run_id="run-1",
                          commit_sha="a" * 40, evidence_path="review.txt",
                          finding_code="BOUNDARY", summary="Evidence directory was symlinked.",
                          proposed_test="Reject any evidence rooted outside a real run directory.")


def test_review_candidate_rejects_symlinked_store(tmp_path):
    run = tmp_path / "executor-evidence" / "inv-001" / "run-1"
    run.mkdir(parents=True)
    (run / "review.txt").write_text("recorded internal review finding")
    (tmp_path / ".autonomy").symlink_to(tmp_path / "executor-evidence", target_is_directory=True)
    with pytest.raises(ValueError, match="symlinked candidate store"):
        regression.record(tmp_path, project_id="inv-001", run_id="run-1",
                          commit_sha="a" * 40, evidence_path="review.txt",
                          finding_code="BOUNDARY", summary="Candidate store was symlinked.",
                          proposed_test="Refuse to store regression candidates outside the designated folder.")
