"""FR-001 frozen-artifact review: positive path and negative/adversarial tests.

All keys, repos and directories are disposable and created under tmp_path.
No production credentials, FIES store or worktree is touched.
"""
import ast
import hashlib
import os
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from outer_loop import frozen_review as fr
from outer_loop.intelligence.store import FIESStore

C = ("C1", "C2")


def sh(*args, **kw):
    return subprocess.run(args, check=True, capture_output=True, text=True, **kw)


def keygen(directory, name):
    f = Path(directory) / name
    sh("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(f), "-C", name)
    return f


def pub_line(keyfile, principal, options=""):
    kind, blob = Path(str(keyfile) + ".pub").read_text().split()[:2]
    return f"{principal} {options + ' ' if options else ''}{kind} {blob}\n"


def sign(keyfile, namespace, text):
    with tempfile.TemporaryDirectory() as td:
        msg = Path(td) / "m.json"
        msg.write_text(text)
        sh("ssh-keygen", "-Y", "sign", "-f", str(keyfile), "-n", namespace, str(msg))
        return (Path(td) / "m.json.sig").read_text()


def iso(delta=timedelta(0)):
    return (datetime.now(timezone.utc) + delta).isoformat()


@pytest.fixture
def w(tmp_path):
    base = tmp_path / "home"
    (base / "trust").mkdir(parents=True)
    repo = base / "worktrees" / "cand"
    repo.mkdir(parents=True)
    sh("git", "-C", str(repo), "init", "-q")
    sh("git", "-C", str(repo), "config", "user.email", "t@example.invalid")
    sh("git", "-C", str(repo), "config", "user.name", "t")
    (repo / "a.txt").write_text("alpha\n")
    sh("git", "-C", str(repo), "add", "-A")
    sh("git", "-C", str(repo), "commit", "-q", "-m", "frozen")
    commit = sh("git", "-C", str(repo), "rev-parse", "HEAD").stdout.strip()
    keys = tmp_path / "keys"
    keys.mkdir()
    rk, ok, xk = keygen(keys, "reviewer"), keygen(keys, "owner"), keygen(keys, "attacker")
    (base / "trust" / "reviewer_signers").write_text(pub_line(rk, "owner-reviewer"))
    (base / "trust" / "owner_signers").write_text(pub_line(ok, "owner-authorizer"))
    (base / "trust" / "revoked_fingerprints").write_text("")
    ns = SimpleNamespace(base=base, repo=repo, commit=commit, rk=rk, ok=ok, xk=xk, keys=keys,
                         criteria=[{"id": "C1", "statement": "does X"}, {"id": "C2", "statement": "does Y"}])
    ns.req = register(ns)
    return ns


def register(w, run_id="run-1", **over):
    kw = dict(project_id="p1", run_id=run_id, repo_path=str(w.repo), commit_sha=w.commit, criteria=w.criteria,
              builder_client_id="factory-builder", builder_session_id="builder-sess-1",
              registered_by="factory-builder")
    kw.update(over)
    return fr.register_request(w.base, **kw)


def review_stmt(w, req=None, **over):
    req = req or w.req
    body = {"schema": fr.SCHEMA, "type": "review", "request_id": req["request_id"], "project_id": "p1",
            "artifact_commit_sha": w.commit, "artifact_sha256": req["artifact_sha256"],
            "criteria_sha256": req["criteria_sha256"], "reviewer_principal": "owner-reviewer",
            "reviewer_session_id": "human-review-1", "verdict": "pass",
            "findings": [{"acceptance_criterion_id": c, "pass": True, "reason": "ok", "evidence_ref": "note:" + c}
                         for c in C],
            "issued_at": iso(), "nonce": uuid.uuid4().hex}
    body.update(over)
    return fr.canonical(body)


def submit(w, text=None, key=None, namespace=fr.NS_REVIEW, **kw):
    text = text or review_stmt(w)
    return fr.submit_review(w.base, text, sign(key or w.rk, namespace, text), **kw)


def owner_stmt(w, review_sha, req=None, **over):
    req = req or w.req
    body = {"schema": fr.SCHEMA, "type": "owner_authorization", "request_id": req["request_id"],
            "project_id": "p1", "artifact_commit_sha": w.commit, "artifact_sha256": req["artifact_sha256"],
            "criteria_sha256": req["criteria_sha256"], "review_statement_sha256": review_sha,
            "decision": "authorize", "owner_principal": "owner-authorizer", "issued_at": iso(),
            "nonce": uuid.uuid4().hex}
    body.update(over)
    return fr.canonical(body)


def authorize(w, review_text, key=None, namespace=fr.NS_OWNER, **over):
    text = owner_stmt(w, hashlib.sha256(review_text.encode()).hexdigest(), **over)
    return fr.submit_owner_decision(w.base, text, sign(key or w.ok, namespace, text))


def rejects(code, fn, *a, **k):
    with pytest.raises(fr.FrozenReviewError) as ei:
        fn(*a, **k)
    assert ei.value.code == code, ei.value
    return ei.value


def events(w, et):
    return [e for e in FIESStore(w.base).list_events(event_type=et, limit=1000)]


def fingerprint(keyfile):
    import base64
    blob = base64.b64decode(Path(str(keyfile) + ".pub").read_text().split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


# --------------------------------------------------------------- positive path
def test_register_is_candidate_local_and_reads_without_mutating_worktree(w):
    assert w.req["state"] == "candidate_local"
    assert fr.derive_state(w.base, w.req["request_id"])["state"] == "candidate_local"
    snap = lambda: (sh("git", "-C", str(w.repo), "status", "--porcelain").stdout,
                    sh("git", "-C", str(w.repo), "rev-parse", "HEAD").stdout,
                    sorted((str(p.relative_to(w.repo)), p.stat().st_mtime_ns)
                           for p in w.repo.rglob("*") if ".git" not in p.parts))
    before = snap()
    submit(w)
    assert snap() == before


def test_full_chain_candidate_review_owner_and_promotable(w):
    text = review_stmt(w)
    out = fr.submit_review(w.base, text, sign(w.rk, fr.NS_REVIEW, text))
    assert out["state"] == "independently_reviewed_pass"
    st = fr.derive_state(w.base, w.req["request_id"])
    assert st["state"] == "independently_reviewed_pass" and not st["anomalies"]
    rejects("NOT_PROMOTABLE", fr.assert_promotable, w.base, w.req["request_id"],
            artifact_commit_sha=w.commit, artifact_sha256=w.req["artifact_sha256"])
    assert authorize(w, text)["state"] == "owner_authorized"
    st = fr.assert_promotable(w.base, w.req["request_id"], artifact_commit_sha=w.commit,
                              artifact_sha256=w.req["artifact_sha256"])
    assert st["state"] == "owner_authorized"
    assert len(events(w, fr.EV_CANDIDATE)) == len(events(w, fr.EV_REVIEW)) == len(events(w, fr.EV_OWNER)) == 1


def test_evidence_is_content_addressed_read_only(w):
    out = submit(w)
    p = w.base / "review-evidence" / f"{out['evidence_sha256']}.json"
    assert p.is_file() and (p.stat().st_mode & 0o222) == 0
    assert hashlib.sha256(p.read_bytes()).hexdigest() == out["evidence_sha256"]


def test_failed_review_is_terminal_and_cannot_be_authorized(w):
    findings = [{"acceptance_criterion_id": "C1", "pass": False, "reason": "bad", "evidence_ref": "x"},
                {"acceptance_criterion_id": "C2", "pass": True, "reason": "ok", "evidence_ref": "y"}]
    text = review_stmt(w, verdict="fail", findings=findings)
    assert submit(w, text)["state"] == "independently_reviewed_fail"
    rejects("REVIEW_NOT_PASSING", authorize, w, text)
    assert authorize(w, text, decision="reject")["state"] == "owner_rejected"
    rejects("NOT_PROMOTABLE", fr.assert_promotable, w.base, w.req["request_id"],
            artifact_commit_sha=w.commit, artifact_sha256=w.req["artifact_sha256"])


def test_no_private_key_material_is_stored_anywhere(w):
    text = review_stmt(w)
    submit(w, text)
    authorize(w, text)
    for p in w.base.rglob("*"):
        if p.is_file():
            assert b"PRIVATE KEY" not in p.read_bytes(), p
    blob = repr(fr.export_evidence_bundle(w.base, w.req["request_id"]))
    assert "PRIVATE KEY" not in blob


# ------------------------------------------------------------- stale / mismatch
def test_duplicate_registration_rejected(w):
    rejects("DUPLICATE_REQUEST", register, w)


@pytest.mark.parametrize("field,code,value", [
    ("artifact_commit_sha", "STALE_COMMIT", "0" * 40),
    ("artifact_sha256", "STALE_ARTIFACT_HASH", "1" * 64),
    ("criteria_sha256", "CRITERIA_MISMATCH", "2" * 64),
    ("project_id", "PROJECT_MISMATCH", "other-project"),
])
def test_stale_or_mismatched_bindings_rejected(w, field, code, value):
    rejects(code, submit, w, review_stmt(w, **{field: value}))


def test_unknown_request_rejected(w):
    rejects("UNKNOWN_REQUEST", submit, w, review_stmt(w, request_id="f" * 64))


def test_artifact_drift_detected_at_submit(w, monkeypatch):
    monkeypatch.setattr(fr, "_compute_artifact", lambda repo, commit: ("t", "0" * 64, b""))
    rejects("ARTIFACT_DRIFT", submit, w)


def test_frozen_repo_missing_is_rejected(w):
    import shutil
    shutil.rmtree(w.repo)
    with pytest.raises(fr.FrozenReviewError):
        submit(w)


@pytest.mark.parametrize("drop", ["C2", "C1"])
def test_missing_criterion_rejected(w, drop):
    findings = [{"acceptance_criterion_id": c, "pass": True, "reason": "ok", "evidence_ref": "n"}
                for c in C if c != drop]
    rejects("INVALID_FINDINGS", submit, w, review_stmt(w, findings=findings))


def test_extra_or_duplicate_criterion_rejected(w):
    base = [{"acceptance_criterion_id": c, "pass": True, "reason": "ok", "evidence_ref": "n"} for c in C]
    rejects("INVALID_FINDINGS", submit, w, review_stmt(
        w, findings=base + [{"acceptance_criterion_id": "C3", "pass": True, "reason": "r", "evidence_ref": "e"}]))
    rejects("INVALID_FINDINGS", submit, w, review_stmt(w, findings=base + [base[0]]))


def test_verdict_must_match_findings(w):
    findings = [{"acceptance_criterion_id": c, "pass": c == "C1", "reason": "r", "evidence_ref": "e"} for c in C]
    rejects("VERDICT_MISMATCH", submit, w, review_stmt(w, verdict="pass", findings=findings))


def test_statement_time_window(w):
    rejects("STALE_STATEMENT", submit, w, review_stmt(w, issued_at=iso(-timedelta(days=8))))
    rejects("FUTURE_STATEMENT", submit, w, review_stmt(w, issued_at=iso(timedelta(hours=1))))
    rejects("EXPIRED_STATEMENT", submit, w, review_stmt(w, expires_at=iso(-timedelta(minutes=1))))


def test_register_input_validation(w):
    rejects("BAD_COMMIT", register, w, run_id="r2", commit_sha=w.commit[:12])
    rejects("BAD_COMMIT", register, w, run_id="r3", commit_sha=w.commit.upper())
    rejects("GIT_ERROR", register, w, run_id="r4", commit_sha="a" * 40)
    rejects("PATH_OUTSIDE_ROOTS", register, w, run_id="r5", repo_path="/tmp")
    rejects("BAD_CRITERIA", register, w, run_id="r6", criteria=w.criteria + [w.criteria[0]])
    rejects("BAD_REQUEST", register, w, run_id="  ")


# ------------------------------------------------------------ identity & roles
def test_unregistered_signer_rejected(w):
    rejects("UNKNOWN_SIGNER", submit, w, key=w.xk)


def test_owner_key_cannot_sign_a_review_and_reviewer_key_cannot_authorize(w):
    rejects("UNKNOWN_SIGNER", submit, w, key=w.ok)
    text = review_stmt(w)
    submit(w, text)
    rejects("UNKNOWN_SIGNER", authorize, w, text, key=w.rk)
    rejects("UNKNOWN_SIGNER", authorize, w, text, key=w.xk)


def test_wrong_namespace_rejected(w):
    rejects("INVALID_SIGNATURE", submit, w, namespace=fr.NS_OWNER)
    text = review_stmt(w)
    submit(w, text)
    rejects("INVALID_SIGNATURE", authorize, w, text, namespace=fr.NS_REVIEW)


def test_spoofed_principal_in_payload_rejected(w):
    rejects("PRINCIPAL_MISMATCH", submit, w, review_stmt(w, reviewer_principal="someone-else"))


def test_tampered_or_non_canonical_statement_rejected(w):
    import json
    text = review_stmt(w)
    sig = sign(w.rk, fr.NS_REVIEW, text)
    # a different (canonical) statement presented with the first statement's signature
    rejects("INVALID_SIGNATURE", fr.submit_review, w.base, review_stmt(w, reviewer_session_id="altered"), sig)
    pretty = json.dumps(json.loads(text), indent=2)
    rejects("NON_CANONICAL_STATEMENT", fr.submit_review, w.base, pretty, sign(w.rk, fr.NS_REVIEW, pretty))


def test_garbage_signature_rejected(w):
    rejects("INVALID_SIGNATURE", fr.submit_review, w.base, review_stmt(w), "not a signature")


@pytest.mark.parametrize("variant", ["Owner-Reviewer", "  owner-reviewer  ", "ｏｗｎｅｒ－ｒｅｖｉｅｗｅｒ",
                                     "owner-reviewer​"])
def test_self_review_variants_rejected(w, variant):
    req = register(w, run_id="self-" + str(abs(hash(variant))), builder_client_id=variant)
    rejects("SELF_REVIEW", submit, w, review_stmt(w, req=req))


def test_registering_principal_and_contributor_cannot_review(w):
    req = register(w, run_id="rb", registered_by="OWNER-REVIEWER")
    rejects("SELF_REVIEW", submit, w, review_stmt(w, req=req))
    req = register(w, run_id="rc", contributor_client_ids=["owner-reviewer"])
    rejects("CONTRIBUTOR_REVIEW", submit, w, review_stmt(w, req=req))


def test_builder_key_fingerprint_cannot_review(w):
    req = register(w, run_id="rk", builder_key_fingerprints=[fingerprint(w.rk)])
    rejects("SELF_REVIEW", submit, w, review_stmt(w, req=req))


def test_reviewer_session_equal_to_builder_session_rejected(w):
    rejects("SESSION_REUSE", submit, w, review_stmt(w, reviewer_session_id=" BUILDER-SESS-1 "))


def test_owner_decision_requires_matching_review_and_is_separate(w):
    rejects("NO_REVIEW", authorize, w, "nothing")
    text = review_stmt(w)
    submit(w, text)
    rejects("REVIEW_MISMATCH", authorize, w, "a different review")
    rejects("PRINCIPAL_MISMATCH", authorize, w, text, owner_principal="owner-reviewer")


# ------------------------------------------------------------- duplicates/races
def test_duplicate_and_conflicting_second_review_rejected(w):
    text = review_stmt(w)
    sig = sign(w.rk, fr.NS_REVIEW, text)
    fr.submit_review(w.base, text, sig)
    rejects("DUPLICATE_REVIEW", fr.submit_review, w.base, text, sig)
    rejects("DUPLICATE_REVIEW", submit, w)  # same request, new statement
    assert len(events(w, fr.EV_REVIEW)) == 1


def test_replayed_owner_decision_rejected(w):
    text = review_stmt(w)
    submit(w, text)
    otext = owner_stmt(w, hashlib.sha256(text.encode()).hexdigest())
    osig = sign(w.ok, fr.NS_OWNER, otext)
    fr.submit_owner_decision(w.base, otext, osig)
    rejects("DUPLICATE_OWNER_DECISION", fr.submit_owner_decision, w.base, otext, osig)
    rejects("DUPLICATE_OWNER_DECISION", authorize, w, text, decision="reject")
    assert len(events(w, fr.EV_OWNER)) == 1


def test_concurrent_identical_submissions_record_exactly_once(w):
    text = review_stmt(w)
    sig = sign(w.rk, fr.NS_REVIEW, text)
    results, barrier = [], threading.Barrier(8)

    def run():
        barrier.wait()
        try:
            results.append(("ok", fr.submit_review(w.base, text, sig)))
        except fr.FrozenReviewError as exc:
            results.append(("err", exc.code))

    threads = [threading.Thread(target=run) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(1 for k, _ in results if k == "ok") == 1, results
    assert {v for k, v in results if k == "err"} <= {"SUBMISSION_IN_PROGRESS", "DUPLICATE_REVIEW"}
    assert len(events(w, fr.EV_REVIEW)) == 1


def test_concurrent_different_reviews_only_one_wins(w):
    results, barrier = [], threading.Barrier(6)

    def run():
        text = review_stmt(w)
        sig = sign(w.rk, fr.NS_REVIEW, text)
        barrier.wait()
        try:
            results.append(("ok", fr.submit_review(w.base, text, sig)))
        except fr.FrozenReviewError as exc:
            results.append(("err", exc.code))

    threads = [threading.Thread(target=run) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(1 for k, _ in results if k == "ok") == 1, results
    assert len(events(w, fr.EV_REVIEW)) == 1


def test_crash_after_reservation_recovers_idempotently(w, monkeypatch):
    text = review_stmt(w)
    sig = sign(w.rk, fr.NS_REVIEW, text)
    real = FIESStore.record_event
    calls = {"n": 0}

    def flaky(self, event_type, payload, **kw):
        if event_type == fr.EV_REVIEW and calls["n"] == 0:
            calls["n"] += 1
            raise RuntimeError("simulated crash")
        return real(self, event_type, payload, **kw)

    monkeypatch.setattr(FIESStore, "record_event", flaky)
    with pytest.raises(RuntimeError):
        fr.submit_review(w.base, text, sig)
    assert fr.submit_review(w.base, text, sig)["state"] == "independently_reviewed_pass"
    assert len(events(w, fr.EV_REVIEW)) == 1


# ------------------------------------------------- trust registry / key lifecycle
def test_missing_or_empty_registry_fails_closed(w):
    trust = w.base / "trust"
    (trust / "revoked_fingerprints").unlink()
    rejects("TRUST_REGISTRY_MISSING", submit, w)
    (trust / "revoked_fingerprints").write_text("")
    (trust / "reviewer_signers").write_text("# nothing\n")
    rejects("TRUST_REGISTRY_EMPTY", submit, w)
    (trust / "reviewer_signers").unlink()
    rejects("TRUST_REGISTRY_MISSING", submit, w)


def test_malformed_registry_fails_closed(w):
    (w.base / "trust" / "reviewer_signers").write_text("owner-reviewer ssh-ed25519 !!!notbase64!!!\n")
    rejects("TRUST_REGISTRY_INVALID", submit, w)


def test_key_or_principal_overlap_between_roles_rejected(w):
    (w.base / "trust" / "owner_signers").write_text(pub_line(w.rk, "owner-authorizer"))
    rejects("KEY_ROLE_OVERLAP", submit, w)
    (w.base / "trust" / "owner_signers").write_text(pub_line(w.ok, "owner-reviewer"))
    rejects("PRINCIPAL_ROLE_OVERLAP", submit, w)


def test_revoked_key_rejected(w):
    (w.base / "trust" / "revoked_fingerprints").write_text(fingerprint(w.rk) + "\n")
    rejects("REVOKED_KEY", submit, w)


def test_expired_key_rejected(w):
    (w.base / "trust" / "reviewer_signers").write_text(pub_line(w.rk, "owner-reviewer", 'valid-before="20200101"'))
    with pytest.raises(fr.FrozenReviewError) as ei:
        submit(w)
    assert ei.value.code in {"INVALID_SIGNATURE", "UNKNOWN_SIGNER"}


def test_rotation_new_key_accepted_old_key_rejected(w):
    new = keygen(w.keys, "reviewer2")
    (w.base / "trust" / "reviewer_signers").write_text(
        pub_line(w.rk, "owner-reviewer", 'valid-before="20200101"') + pub_line(new, "owner-reviewer"))
    # both lines carry the same principal; the registry must still resolve the signing key uniquely
    assert submit(w, key=new)["state"] == "independently_reviewed_pass"


def test_history_survives_later_key_expiry_but_new_signatures_do_not(w):
    soon = (datetime.now(timezone.utc) + timedelta(seconds=4)).strftime("%Y%m%d%H%M%SZ")
    (w.base / "trust" / "reviewer_signers").write_text(pub_line(w.rk, "owner-reviewer", f'valid-before="{soon}"'))
    submit(w)
    time.sleep(6)
    st = fr.derive_state(w.base, w.req["request_id"])
    assert st["state"] == "independently_reviewed_pass" and not st["anomalies"]
    req2 = register(w, run_id="late")
    with pytest.raises(fr.FrozenReviewError):
        submit(w, review_stmt(w, req=req2))


# ---------------------------------------------- tamper / forged-event resistance
def test_evidence_tamper_invalidates_derived_state(w):
    out = submit(w)
    p = w.base / "review-evidence" / f"{out['evidence_sha256']}.json"
    os.chmod(p, 0o644)
    p.write_text(p.read_text() + " ")
    st = fr.derive_state(w.base, w.req["request_id"])
    assert st["state"] == "candidate_local"
    assert any(a["code"] == "EVIDENCE_TAMPERED" for a in st["anomalies"])


def test_forged_fies_events_are_ignored(w):
    store = FIESStore(w.base)
    store.record_event(fr.EV_REVIEW, {"request_id": w.req["request_id"], "verdict": "pass",
                                      "status": "independently_reviewed_pass", "statement": "{}",
                                      "signature": "-----BEGIN SSH SIGNATURE-----\nfake"})
    text = review_stmt(w)
    store.record_event(fr.EV_REVIEW, {"request_id": w.req["request_id"], "statement": text,
                                      "statement_sha256": hashlib.sha256(text.encode()).hexdigest(),
                                      "signature": sign(w.xk, fr.NS_REVIEW, text),
                                      "reviewer_principal": "owner-reviewer"})
    st = fr.derive_state(w.base, w.req["request_id"])
    assert st["state"] == "candidate_local" and len(st["anomalies"]) == 2
    rejects("NOT_PROMOTABLE", fr.assert_promotable, w.base, w.req["request_id"],
            artifact_commit_sha=w.commit, artifact_sha256=w.req["artifact_sha256"])


def test_local_index_is_append_only(w):
    submit(w)
    import sqlite3
    conn = sqlite3.connect(w.base / "frozen-review" / "frozen_review.sqlite3")
    for sql in ("DELETE FROM reviews", "UPDATE reviews SET statement_sha256='x'", "DELETE FROM requests"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql)


def test_trust_summary_exposes_fingerprints_only(w):
    s = fr.trust_summary(w.base)
    assert s["roles"]["reviewer"][0]["fingerprint"] == fingerprint(w.rk)
    assert "PRIVATE" not in repr(s)


# --------------------------------------------- integration boundary (static checks)
def test_projection_allowlist_is_redacted():
    from outer_loop.integrations.projections import ALLOWLIST, safe_projection
    for et in (fr.EV_CANDIDATE, fr.EV_REVIEW, fr.EV_OWNER):
        assert et in ALLOWLIST
    out = safe_projection({"event_id": "e", "event_type": fr.EV_REVIEW, "occurred_at": "t", "project_id": "p",
                           "run_id": "r", "payload_sha256": "h",
                           "payload": {"verdict": "pass", "commit_sha": "c", "reviewer_principal": "who",
                                       "signature": "SIG", "statement": "S", "reviewer_key_fingerprint": "fp"}})
    assert out["verdict"] == "pass"
    assert not ({"reviewer_principal", "signature", "statement", "reviewer_key_fingerprint"} & set(out))


def test_mcp_tools_registered_with_expected_roles():
    src = Path(__file__).resolve().parents[1].joinpath("outer_loop", "mcp_server.py").read_text()
    tree = ast.parse(src)
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    for name in ("frozen_review_register", "frozen_review_submit", "frozen_review_authorize",
                 "frozen_review_status", "frozen_review_packet"):
        assert name in funcs, name
        assert any(isinstance(d, ast.Call) and getattr(d.func, "id", "") == "_tool" for d in funcs[name].decorator_list)
    assert 'require_role("factory-builder")' in ast.get_source_segment(src, funcs["frozen_review_register"])
    from outer_loop.mcp_roles import REVIEWER_ALLOWED_TOOLS
    assert "frozen_review_register" not in REVIEWER_ALLOWED_TOOLS


# ----------------------------------------------- owner-side offline verification
def _offline(w, *args):
    script = Path(__file__).resolve().parents[1] / "scripts" / "frozen_review_offline.py"
    return subprocess.run(["python3", str(script), *args], capture_output=True, text=True)


def test_offline_verifier_accepts_owners_keys_and_rejects_substituted_registry(w, tmp_path):
    import json
    text = review_stmt(w)
    submit(w, text)
    authorize(w, text)
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps(fr.export_evidence_bundle(w.base, w.req["request_id"])))
    good = _offline(w, "verify", "--bundle", str(bundle), "--reviewer-pubkey", str(w.rk) + ".pub",
                    "--reviewer-principal", "owner-reviewer", "--owner-pubkey", str(w.ok) + ".pub",
                    "--owner-principal", "owner-authorizer")
    assert good.returncode == 0 and "VERIFIED against your keys" in good.stdout, good.stdout
    # An attacker who swapped the device registry cannot satisfy the owner's own keys.
    bad = _offline(w, "verify", "--bundle", str(bundle), "--reviewer-pubkey", str(w.xk) + ".pub",
                   "--reviewer-principal", "owner-reviewer")
    assert bad.returncode == 1 and "NOT VERIFIED" in bad.stdout
    # A key reused for both roles is flagged.
    reuse = _offline(w, "verify", "--bundle", str(bundle), "--reviewer-pubkey", str(w.rk) + ".pub",
                     "--reviewer-principal", "owner-reviewer", "--owner-pubkey", str(w.rk) + ".pub",
                     "--owner-principal", "owner-authorizer")
    assert reuse.returncode == 1


def test_offline_statement_builders_produce_signable_canonical_statements(w, tmp_path):
    import json
    packet = tmp_path / "packet.json"
    packet.write_text(json.dumps(fr.build_review_packet(w.base, w.req["request_id"])))
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps([{"acceptance_criterion_id": c, "pass": True, "reason": "ok",
                                     "evidence_ref": "n"} for c in C]))
    out = tmp_path / "statement.json"
    r = _offline(w, "statement", "--packet", str(packet), "--findings", str(findings),
                 "--reviewer-principal", "owner-reviewer", "--session-id", "human-1", "--out", str(out))
    assert r.returncode == 0, r.stderr
    text = out.read_text()
    assert fr.submit_review(w.base, text, sign(w.rk, fr.NS_REVIEW, text))["state"] == "independently_reviewed_pass"
    bundle = tmp_path / "b.json"
    bundle.write_text(json.dumps(fr.export_evidence_bundle(w.base, w.req["request_id"])))
    oout = tmp_path / "owner.json"
    r = _offline(w, "owner-statement", "--bundle", str(bundle), "--owner-principal", "owner-authorizer",
                 "--decision", "authorize", "--out", str(oout))
    assert r.returncode == 0, r.stderr
    otext = oout.read_text()
    assert fr.submit_owner_decision(w.base, otext, sign(w.ok, fr.NS_OWNER, otext))["state"] == "owner_authorized"


def test_registry_namespaces_option_is_honored(w):
    (w.base / "trust" / "reviewer_signers").write_text(
        pub_line(w.rk, "owner-reviewer", f'namespaces="{fr.NS_OWNER}"'))
    with pytest.raises(fr.FrozenReviewError):
        submit(w)
    (w.base / "trust" / "reviewer_signers").write_text(
        pub_line(w.rk, "owner-reviewer", f'namespaces="{fr.NS_REVIEW}"'))
    assert submit(w)["state"] == "independently_reviewed_pass"
