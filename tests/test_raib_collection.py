import datetime as dt
import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from outer_loop import raib_collection as rc


def candidate(repo_id=123, sha="b" * 40, license_signal="MIT"):
    return {
        "candidate_id": f"github:{repo_id}:{sha}",
        "provider": "github",
        "repository_id": repo_id,
        "repository": "example/godot-demo",
        "commit_sha": sha,
        "url": "https://github.com/example/godot-demo",
        "license_signal": license_signal,
        "description": "A source project",
        "signals": {"stars": 42, "archived": False},
    }


@pytest.fixture
def setup(tmp_path):
    ledger = rc.Ledger(tmp_path / "ledger.sqlite3")
    row = candidate()
    ledger.upsert_candidates([row], "run-test")
    batch, created = ledger.create_batch([row], "screen-v1")
    assert created
    ledger.mark_published(
        batch["batch_id"], "thread-123456", "msg-review-123456", "key"
    )
    config = {
        "enabled": True,
        "discovery_enabled": True,
        "review_publish_enabled": True,
        "decision_poll_enabled": True,
        "ingest_enabled": True,
        "policy_version": "screen-v1",
        "limits": {
            "review_batch_max": 10,
            "max_ingest_jobs_per_cycle": 2,
            "max_archive_bytes": 1024 * 1024,
            "max_archive_members": 100,
            "max_expanded_bytes": 4 * 1024 * 1024,
            "download_timeout_seconds": 5,
            "decision_expiry_days": 14,
            "min_free_disk_bytes": 1,
        },
        "storage": {
            "ledger_path": str(tmp_path / "ledger.sqlite3"),
            "backup_dir": str(tmp_path / "backups"),
            "download_staging": str(tmp_path / "downloads"),
            "review_exports": str(tmp_path / "reviews"),
            "raib_root": str(tmp_path / "bank"),
        },
        "communications": {
            "plannotator_cli": "/not/used",
            "collector_session": "test-collector",
        },
        "authorization": {
            "principal_actor": "claude-desktop-principal",
            "principal_sessions": ["claude-desktop-verified"],
        },
    }
    return ledger, batch, config, row


def decision(batch, choice="APPROVE", *, cid=None, review_message="msg-review-123456"):
    return {
        "schema_version": "raib.decision_batch.v1",
        "batch_id": batch["batch_id"],
        "batch_digest": batch["batch_digest"],
        "review_nonce": batch["review_nonce"],
        "review_message_id": review_message,
        "decision_revision": 1,
        "principal_actor": "claude-desktop-principal",
        "decided_at": rc.utc_now(),
        "decisions": [
            {
                "candidate_id": cid or batch["candidates"][0]["candidate_id"],
                "decision": choice,
                "rationale": "Reviewed exact source, provenance, license, and revision.",
                "license_review": "CLEAR" if choice == "APPROVE" else "NEEDS_REVIEW",
            }
        ],
    }


def message(mid, session, body, kind="agent"):
    return {
        "id": mid,
        "author": {"kind": kind, "session": session},
        "body": body,
    }


def fenced(value):
    return "~~~raib-decision-batch\n" + json.dumps(value) + "\n~~~"


def test_review_digest_ignores_description_but_binds_revision(setup):
    _, batch, _, _ = setup
    first = rc.review_scope_digest(batch)
    batch["candidates"][0]["description"] = "untrusted copy changed"
    assert rc.review_scope_digest(batch) == first
    batch["candidates"][0]["commit_sha"] = "c" * 40
    assert rc.review_scope_digest(batch) != first


def test_schema_and_semantics_reject_unknown_mismatch_and_unclear_license(setup):
    _, batch, _, _ = setup
    valid = decision(batch)
    rc.validate_decision_semantics(
        batch, valid, review_message_id="msg-review-123456", expiry_days=14
    )
    invalid = json.loads(json.dumps(valid))
    invalid["batch_digest"] = "c" * 64
    with pytest.raises(rc.CollectionError, match="batch_digest"):
        rc.validate_decision_semantics(
            batch, invalid, review_message_id="msg-review-123456", expiry_days=14
        )
    invalid = decision(batch, cid="github:999:" + "d" * 40)
    with pytest.raises(rc.CollectionError, match="unknown"):
        rc.validate_decision_semantics(
            batch, invalid, review_message_id="msg-review-123456", expiry_days=14
        )
    invalid = decision(batch)
    invalid["decisions"][0]["license_review"] = "NEEDS_REVIEW"
    with pytest.raises(rc.CollectionError, match="CLEAR"):
        rc.validate_decision_semantics(
            batch, invalid, review_message_id="msg-review-123456", expiry_days=14
        )


def test_decision_parser_requires_exact_authorized_agent_session(setup):
    _, batch, _, _ = setup
    body = fenced(decision(batch))
    thread = {
        "thread": {
            "messages": [
                message(
                    "msg-prose-123456", "claude-desktop-verified", "APPROVE everything"
                ),
                message("msg-wrong-123456", "random-agent", body),
                message("msg-human-123456", None, body, kind="person"),
                message("msg-good-123456", "claude-desktop-verified", body),
            ]
        }
    }
    got = rc.parse_decision_messages(
        thread,
        authorized_sessions={"claude-desktop-verified"},
        expected_actor="claude-desktop-principal",
        batch=batch,
        review_message_id="msg-review-123456",
        expiry_days=14,
    )
    assert [item[0] for item in got] == ["msg-good-123456"]


@pytest.mark.parametrize(
    "choice,expected_jobs", [("APPROVE", 1), ("REJECT", 0), ("DEFER", 0)]
)
def test_decisions_queue_only_approve_and_replay_is_idempotent(
    setup, choice, expected_jobs
):
    ledger, batch, _, _ = setup
    payload = decision(batch, choice)
    first = ledger.accept_decision(
        {"batch_id": batch["batch_id"]}, "message-approval-123456", payload
    )
    second = ledger.accept_decision(
        {"batch_id": batch["batch_id"]}, "message-approval-123456", payload
    )
    assert first[choice] == 1
    assert second["duplicate"] == 1
    with ledger.connect() as conn:
        assert (
            conn.execute("select count(*) from ingestion_jobs").fetchone()[0]
            == expected_jobs
        )
        assert conn.execute("select count(*) from decisions").fetchone()[0] == 1


def test_batch_digest_prevents_duplicate_review_batch(setup):
    ledger, batch, _, row = setup
    second, created = ledger.create_batch([row], "screen-v1")
    assert not created
    assert second["batch_id"] == batch["batch_id"]
    with ledger.connect() as conn:
        assert conn.execute("select count(*) from batches").fetchone()[0] == 1


def test_expired_lease_is_reclaimed(setup):
    ledger, batch, _, _ = setup
    ledger.accept_decision(
        {"batch_id": batch["batch_id"]},
        "message-approval-123456",
        decision(batch),
    )
    first = ledger.claim_job(lease_seconds=-1)
    assert first and first["state"] == "DOWNLOADING"
    second = ledger.claim_job()
    assert second and second["job_id"] == first["job_id"]
    assert second["attempts"] == 2


def test_real_ingest_path_writes_raib_cas_and_stops_before_preprocessing(
    setup, monkeypatch, tmp_path
):
    ledger, batch, config, _row = setup
    ledger.accept_decision(
        {"batch_id": batch["batch_id"]},
        "message-approval-123456",
        decision(batch),
    )
    job = ledger.claim_job()
    assert job

    def fake_download(candidate_row, target, **kwargs):
        with zipfile.ZipFile(target, "w") as archive:
            archive.writestr("project/LICENSE", "MIT")
            archive.writestr("project/README.md", "source artifact")
        data = target.read_bytes()
        return hashlib.sha256(data).hexdigest(), len(data)

    monkeypatch.setattr(rc, "download_github_archive", fake_download)
    monkeypatch.setattr(rc, "verify_github_candidate", lambda candidate, token: None)
    result = rc.ingest_candidate(ledger, job, config, token=None)
    assert result["state"] == rc.FINAL_STATE
    assert result["reference_id"].startswith("auto-github-123-")
    bank_root = Path(config["storage"]["raib_root"])
    object_path = (
        bank_root / "objects" / "sha256" / result["sha256"][:2] / result["sha256"]
    )
    assert object_path.is_file()
    assert hashlib.sha256(object_path.read_bytes()).hexdigest() == result["sha256"]
    catalog = sqlite3.connect(bank_root / "catalog.sqlite3")
    record = catalog.execute(
        "select sha256,extraction_status from reference_artifact where reference_id=?",
        (result["reference_id"],),
    ).fetchone()
    assert record == (result["sha256"], "NOT_RUN")
    with ledger.connect() as conn:
        state = conn.execute(
            "select state from ingestion_jobs where job_id=?", (job["job_id"],)
        ).fetchone()[0]
        event = conn.execute(
            "select detail_json from events where event_type='ingestion.completed'"
        ).fetchone()[0]
    assert state == rc.FINAL_STATE
    assert json.loads(event)["preprocessing_invoked"] is False


def test_locked_bank_ingest_restores_read_only_directories_on_failure(
    tmp_path, monkeypatch
):
    bank = rc.ReferenceBank(tmp_path / "bank")
    bank.objects.chmod(0o555)
    source = tmp_path / "source.zip"
    source.write_bytes(b"archive")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()

    def fail(_source, _manifest):
        raise RuntimeError("simulated catalog failure")

    monkeypatch.setattr(bank, "ingest", fail)
    with pytest.raises(RuntimeError, match="catalog failure"):
        rc.ingest_into_locked_bank(bank, source, {}, digest)
    assert (bank.objects.stat().st_mode & 0o777) == 0o555
    assert ((bank.objects / digest[:2]).stat().st_mode & 0o777) == 0o555


def test_zip_traversal_and_expansion_are_rejected(tmp_path):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("../escape", "no")
    with pytest.raises(rc.ReferenceBankError):
        rc.ReferenceBank.inspect_zip(bad)


def test_bounded_redirect_refuses_unapproved_host():
    handler = rc.BoundedRedirect()
    with pytest.raises(rc.CollectionError, match="redirect"):
        handler.redirect_request(
            None, None, 302, "Found", {}, "https://example.com/file"
        )


def test_fail_closed_without_principal_session(setup):
    ledger, _batch, config, _ = setup

    class FakePlannotator:
        def read_thread(self, thread_id):
            raise AssertionError("must not read thread without an allowlist")

    config["authorization"]["principal_sessions"] = []
    assert rc.poll_decisions(config, ledger, FakePlannotator()) == []
    with ledger.connect() as conn:
        event = conn.execute(
            "select count(*) from events where event_type='decision.poll_fail_closed'"
        ).fetchone()[0]
    assert event == 1


def test_review_idempotency_key_is_bound_to_durable_nonce(setup):
    ledger, batch, config, row = setup

    class FakePlannotator:
        def publish(self, published_batch, attachment, key):
            assert published_batch["batch_id"] == batch["batch_id"]
            assert attachment.is_file()
            assert key.endswith("-" + batch["review_nonce"])
            return {"thread_id": "thread-new-123456", "message_id": "msg-new-123456"}

    result = rc.publish_batch(config, ledger, [row], FakePlannotator())
    assert result["batch_id"] == batch["batch_id"]


def test_rate_limit_failure_retries_at_github_reset(setup, monkeypatch):
    ledger, batch, config, _ = setup
    ledger.accept_decision(
        {"batch_id": batch["batch_id"]},
        "message-approval-123456",
        decision(batch),
    )
    reset = 1_900_000_000
    monkeypatch.setattr(
        rc,
        "ingest_candidate",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            rc.CollectionError(f"github_http_403: retry_after= rate_reset={reset}")
        ),
    )
    config["limits"]["max_ingest_jobs_per_cycle"] = 1
    assert rc.drain_jobs(config, ledger) == []
    with ledger.connect() as conn:
        row = conn.execute(
            "select state,next_attempt_at,error_detail from ingestion_jobs"
        ).fetchone()
    assert row["state"] == "RETRYABLE_FAILURE"
    expected = dt.datetime.fromtimestamp(reset, dt.UTC) + dt.timedelta(seconds=5)
    assert dt.datetime.fromisoformat(row["next_attempt_at"]) == expected
    assert f"rate_reset={reset}" in row["error_detail"]


def test_disabled_ingest_does_not_claim_jobs(setup):
    ledger, batch, config, _ = setup
    ledger.accept_decision(
        {"batch_id": batch["batch_id"]},
        "message-approval-123456",
        decision(batch),
    )
    config["ingest_enabled"] = False
    assert rc.drain_jobs(config, ledger) == []
    with ledger.connect() as conn:
        assert (
            conn.execute("select state from ingestion_jobs").fetchone()[0]
            == "QUEUED_FOR_INGESTION"
        )


def test_backup_is_valid_sqlite(setup, tmp_path):
    ledger, _, _, _ = setup
    target = rc.backup_ledger(ledger, tmp_path / "backups")
    assert target.is_file()
    assert (ledger.path.stat().st_mode & 0o777) == 0o600
    assert (target.stat().st_mode & 0o777) == 0o600
    with sqlite3.connect(target) as conn:
        assert conn.execute("pragma integrity_check").fetchone()[0] == "ok"


def test_normalization_is_stable_and_scoring_is_only_heuristic():
    repo = {
        "id": 77,
        "full_name": "example/blender-pbr",
        "html_url": "https://github.com/example/blender-pbr",
        "description": "Blender PBR source",
        "stargazers_count": 5,
        "forks_count": 1,
        "archived": False,
        "language": "Python",
        "updated_at": "2026-11-17T00:00:00Z",
        "size": 50,
        "topics": ["blender"],
    }
    first = rc.normalize_candidate(repo, "a" * 40, "MIT", {})
    second = rc.normalize_candidate(repo, "a" * 40, "MIT", {})
    assert first == second
    assert first["candidate_id"] == "github:77:" + "a" * 40
    assert rc.score_candidate(first)[0] >= 2


def test_private_literal_download_hosts_are_refused():
    for host in ("127.0.0.1", "::1", "169.254.169.254", "10.0.0.5"):
        with pytest.raises(rc.CollectionError):
            rc._public_hostname(host)


def test_submit_principal_decision_posts_exact_fenced_payload(setup):
    _ledger, batch, config, _ = setup

    class FakePlannotator:
        def __init__(self):
            self.calls = []

        def reply(self, thread_id, body, key):
            self.calls.append((thread_id, body, key))
            return {"thread_id": thread_id, "message_id": "msg-decision-123456"}

    fake = FakePlannotator()
    result = rc.submit_principal_decision(config, decision(batch), fake)
    assert result["thread_id"] == "thread-123456"
    assert len(fake.calls) == 1
    assert fake.calls[0][1].startswith("~~~raib-decision-batch")
    embedded = json.loads(fake.calls[0][1].split("\n", 1)[1].rsplit("\n", 1)[0])
    assert embedded["batch_digest"] == batch["batch_digest"]


def test_submit_principal_decision_rejects_actor_mismatch(setup):
    _, batch, config, _ = setup

    class NeverCalled:
        def reply(self, *args):
            raise AssertionError("invalid actor must not publish")

    payload = decision(batch)
    payload["principal_actor"] = "other-agent"
    with pytest.raises(rc.CollectionError, match="actor"):
        rc.submit_principal_decision(config, payload, NeverCalled())
