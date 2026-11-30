"""Factory twin evidence projection: immutable FIES, privacy and truthfulness."""
import hashlib
import json

from outer_loop.intelligence import factory_twin_projection as twin


def event(key, typ, ts="2026-11-13T10:01:00Z", *, project="p", payload="{}"):
    return {"event_id": key, "event_type": typ, "occurred_at": ts,
            "payload_json": payload, "payload_sha256": hashlib.sha256(payload.encode()).hexdigest(),
            "project_id": project, "run_id": key}


def test_immutable_verified_mapping_and_redaction():
    rows = [
        event("1", "inner_loop.run_started", payload='{"secret":"DO_NOT_EXPORT"}'),
        event("2", "learning.candidate_eligible"),
        event("3", "nonsense.unknown"),
        event("4", "promotion.approved", ts="naive"),
        event("5", "fies.recorded"),
    ]
    rows[-1]["payload_sha256"] = "0" * 64
    before = json.dumps(rows, sort_keys=True)
    data = twin.project(rows, generated_at="2026-11-13T11:00:00Z")
    assert json.dumps(rows, sort_keys=True) == before
    assert data["mode"] == "historical_replay"
    assert data["counts"]["shown"] == 2
    assert data["counts"]["unmapped_or_invalid"] == 2
    assert data["integrity_drops"]["source_hash_mismatch"] == 1
    assert {e["station"] for e in data["events"]} == {"builder", "learning"}
    assert "DO_NOT_EXPORT" not in json.dumps(data)
    assert '"project_id"' not in json.dumps(data)


def test_unrecognized_types_never_animate():
    assert twin.classify("<script>alert(1)</script>") is None
    assert twin.classify("unknown.unlogged") is None
    assert twin.classify("inner_loop.run_started") == "builder"


def test_bounded_sorted_timeline():
    rows = [event(str(i), "inner_loop.run_started", f"2026-11-13T10:{i%60:02}:00Z")
            for i in range(twin.MAX_EVENTS + 10)]
    data = twin.project(rows, generated_at="2026-11-13T11:00:00Z")
    assert len(data["events"]) == twin.MAX_EVENTS
    assert data["counts"]["omitted_by_cap"] == 10
    assert data["events"] == sorted(data["events"], key=lambda x: (x["at"], x["ref"], x["type"]))
