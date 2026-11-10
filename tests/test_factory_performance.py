import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone

import pytest

from outer_loop.intelligence import factory_performance as fp

T0 = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)


def ev(i, typ, proj="p1", run="r1", ts="2026-11-02T12:00:00+00:00", **payload):
    pj = json.dumps(payload, sort_keys=True)
    return {"event_id": f"e{i:03d}", "event_type": typ, "occurred_at": ts, "project_id": proj, "run_id": run,
            "artifact_id": None, "payload_json": pj, "payload_sha256": hashlib.sha256(pj.encode()).hexdigest()}


def data(events=(), experiments=(), assessments=()):
    return {"events": list(events), "experiments": list(experiments), "assessments": list(assessments), "approvals": []}


def mid(r, i):
    return next(m for m in r["metrics"] if m["id"] == i)


def test_wilson_and_percentile_and_sign():
    assert fp.wilson(0, 0) is None
    lo, hi = fp.wilson(5, 10)
    assert lo < 0.5 < hi and 0.23 < lo < 0.25
    assert fp.percentile([], 50) is None and fp.percentile([3, 1, 2], 50) == 2 and fp.percentile([1, 2, 3, 4], 90) == 4
    assert fp.sign_test_p(0, 0) is None and fp.sign_test_p(5, 0) == 0.0625 and fp.sign_test_p(3, 3) == 1.0


def test_empty_data_zero_denominator_is_undefined_not_zero():
    r = fp.compute(data())
    m = mid(r, "independent_acceptance")
    assert m["status"] == fp.UNDEFINED and m["value"] is None and m["denominator"] == 0
    assert mid(r, "run_completion")["value"] is None
    assert r["as_of"] is None


def test_unavailable_metrics_never_get_values():
    r = fp.compute(data())
    for i in ("compute_use", "token_use", "api_cost", "cost_per_accepted", "handback_success", "manual_recovery", "review_wait"):
        assert mid(r, i)["status"] == fp.UNAVAIL and mid(r, i)["value"] is None
    assert mid(r, "runs_without_human")["status"] == fp.INSUFFICIENT


def test_duplicates_replay_and_hash_mismatch_excluded_and_counted():
    a = ev(1, "inner_loop.run_started", run_number=1)
    dup_id = dict(a)
    replay = {**ev(2, "inner_loop.run_started", run_number=1), "occurred_at": "2026-11-03T00:00:00+00:00"}
    bad = {**ev(3, "inner_loop.run_started", proj="p2", run_number=1), "payload_sha256": "0" * 64}
    r = fp.compute(data([a, dup_id, replay, bad]))
    i = r["integrity"]
    assert i["duplicate_event_id"] == 1 and i["replayed_duplicate"] == 1 and i["source_hash_mismatch"] == 1 and i["used_events"] == 1
    assert mid(r, "runs_started")["value"] == 1


def test_disposable_excluded():
    r = fp.compute(data([ev(1, "inner_loop.run_started", proj="dt-demo", run_number=1), ev(2, "inner_loop.run_started", proj="p", run="r9", disposable=True)]))
    assert r["integrity"]["excluded_disposable"] == 2 and mid(r, "runs_started")["value"] == 0


def test_missing_and_naive_timestamps_counted_not_guessed():
    r = fp.compute(data([ev(1, "inner_loop.run_started", ts=None, run_number=1), ev(2, "inner_loop.run_started", proj="p2", ts="2026-11-02T12:00:00", run_number=1)]))
    assert r["integrity"]["missing_or_naive_timestamp"] == 2 and r["as_of"] is None
    assert mid(r, "lead_time_median_h")["status"] == fp.INSUFFICIENT


def run_events(start_i, proj, run, n, outcome="promoted", hours=2, ts="2026-11-02T10:00:00+00:00"):
    t = datetime.fromisoformat(ts)
    sub = (t.replace(hour=t.hour + hours)).isoformat()
    return [ev(start_i, "inner_loop.run_started", proj, run, ts, run_number=n),
            ev(start_i + 1, "inner_loop.run_submitted", proj, run, sub, commit_sha="a" * 40, inner_loop_gate_status="passed", outcome=None, phase="paused"),
            ev(start_i + 2, "inner_loop.evaluation_plan_submitted", proj, run, sub, outcome=outcome, criterion_count=3)]


def test_run_kpis_failed_interrupted_repeated():
    es = run_events(1, "pA", "r1", 1, "escalated") + run_events(10, "pA", "r2", 2, "promoted") + [ev(20, "inner_loop.run_started", "pB", "r3", "2026-11-02T10:00:00+00:00", run_number=1)]
    r = fp.compute(data(es))
    assert mid(r, "runs_started")["value"] == 3
    c = mid(r, "run_completion")
    assert (c["numerator"], c["denominator"]) == (2, 3)
    assert mid(r, "lead_time_median_h")["value"] == 2.0 and mid(r, "lead_time_median_h")["n"] == 2
    fpz = mid(r, "first_pass")  # pA first run escalated; pB has no plan -> excluded
    assert (fpz["numerator"], fpz["denominator"]) == (0, 1)
    rw = mid(r, "rework")
    assert (rw["numerator"], rw["denominator"]) == (1, 2)
    assert mid(r, "retry_overhead")["numerator"] == 1
    ce = mid(r, "run_evidence_complete")
    assert (ce["numerator"], ce["denominator"]) == (2, 3)


def test_submit_before_start_not_in_lead_time_and_orphan_counted():
    es = run_events(1, "pA", "r1", 1, hours=2)
    es[1]["occurred_at"] = "2026-11-02T08:00:00+00:00"  # before start
    es += [ev(9, "inner_loop.run_submitted", "pX", "rX", "2026-11-02T10:00:00+00:00", commit_sha="b" * 40, phase="paused")]
    r = fp.compute(data(es))
    assert mid(r, "lead_time_median_h")["status"] == fp.INSUFFICIENT
    assert r["integrity"]["orphan_submissions"] == 1


def test_local_promotion_not_counted_as_independent():
    r = fp.compute(data(run_events(1, "pA", "r1", 1, "promoted")))
    assert mid(r, "locally_promoted")["value"] == 1.0
    assert mid(r, "independent_accepted")["value"] == 0
    assert mid(r, "independent_acceptance")["status"] == fp.UNDEFINED


def test_conflicting_review_states_do_not_inflate_acceptance():
    es = [ev(1, "frozen_review.candidate_registered", status="candidate_local"), ev(2, "frozen_review.owner_decision_recorded", proj="p2", run="r2", status="owner_rejected")]
    r = fp.compute(data(es))
    assert mid(r, "independent_accepted")["value"] == 0
    assert mid(r, "independent_acceptance")["denominator"] == 1 and mid(r, "independent_acceptance")["value"] == 0.0


def test_gate_flag_is_not_fr001_independent_acceptance():
    g = {"independent_evaluation": True, "verdict": "provisional", "evidence_level": "objective_verified"}
    r = fp.compute(data(experiments=[exp(1, gate=g), exp(2, gate={**g, "verdict": "accepted"})]))
    assert mid(r, "independent_accepted")["value"] == 0 and mid(r, "independent_acceptance")["status"] == fp.UNDEFINED
    e = mid(r, "exp_gate_accepted")
    assert (e["numerator"], e["denominator"]) == (1, 2) and "not an authenticated" in e["note"]


def test_domain_trend_listed_not_fitted_with_three_points():
    r = fp.compute(data(experiments=[exp(1), exp(2), exp(3)]))
    m = mid(r, "domain_trend")
    assert m["status"] == fp.COMPUTED and "d" in m["value"] and "no trend" in m["note"]


def test_rounded_recorded_delta_not_flagged():
    r = fp.compute(data(experiments=[exp(1, base=0.9667, cand=0.9333, metrics={"delta_mean": -0.0333})]))
    assert r["integrity"]["delta_inconsistent"] == 0


def test_scenario_provisional_and_candidate_handling():
    es = [ev(1, "scenario.result", status="pass"), ev(2, "scenario.result", run="r2", status="passed_non_independent", evidence_class="same_session_non_independent"),
          ev(3, "scenario.result", run="r3", status="candidate"), ev(4, "scenario.result", run="r4", status="failed")]
    m = mid(fp.compute(data(es)), "scenario_pass")
    assert (m["numerator"], m["denominator"]) == (2, 3)


def test_scenario_pass_with_no_failures_carries_bias_note():
    m = mid(fp.compute(data([ev(1, "scenario.result", status="pass")])), "scenario_pass")
    assert "bias" in m["note"]


def exp(i, status="evaluated", base=0.5, cand=0.6, approved=None, gate=None, metrics=None, created="2026-11-02T10:00:00+00:00"):
    mm = {"baseline_mean": base, "candidate_mean": cand, "generation": i, "domain": "d", **(metrics or {})}
    return {"experiment_id": f"x{i}", "name": f"n{i}", "status": status, "created_at": created, "approved_by": approved,
            "metrics_json": json.dumps(mm), "gate_json": json.dumps(gate or {"evidence_level": "provisional_single_session"})}


def test_experiments_zero_approved_is_measured_zero_and_missing_scores_unavailable():
    r = fp.compute(data(experiments=[exp(1), exp(2, base=None, cand=None, status="blocked")]))
    a = mid(r, "exp_approved")
    assert a["status"] == fp.COMPUTED and a["value"] == 0.0 and a["denominator"] == 2
    assert mid(r, "exp_measured")["value"] == 1
    assert r["experiments"][1]["delta"] is None


def test_recorded_delta_conflict_flagged_and_no_trend_below_3_points():
    r = fp.compute(data(experiments=[exp(1, metrics={"delta_mean": 0.5})]))
    assert r["integrity"]["delta_inconsistent"] == 1
    assert mid(r, "domain_trend")["status"] == fp.INSUFFICIENT


def test_assessments_split_by_reviewer_class():
    a = lambda rid, d: {"reviewer_id": rid, "decision": d, "created_at": "2026-11-02T10:00:00+00:00"}  # noqa: E731
    r = fp.compute(data(assessments=[a("claude-ai-proxy-curator", "needs_revision"), a("claude-ai-proxy-curator", "accept"), a("hendra", "accept"), a("deterministic-validator-v1", "accept")]))
    assert mid(r, "assess_revision_ai_proxy")["denominator"] == 2 and mid(r, "assess_revision_ai_proxy")["numerator"] == 1
    assert mid(r, "assess_revision_named_other")["denominator"] == 1
    assert mid(r, "assess_revision_deterministic")["numerator"] == 0


def test_window_and_timezone_boundary():
    # 2026-11-02T17:30Z is 2026-11-03 00:30 in Asia/Jakarta, still 11-02 in UTC
    es = [ev(1, "inner_loop.run_started", ts="2026-11-02T17:30:00+00:00", run_number=1), ev(2, "inner_loop.run_started", proj="p2", ts="2026-11-12T00:00:00+00:00", run_number=1)]
    jk = fp.compute(data(es), tz="Asia/Jakarta")["series"]["runs_started_per_day"]
    ut = fp.compute(data(es), tz="UTC")["series"]["runs_started_per_day"]
    assert jk[0][0] == "2026-11-03" and ut[0][0] == "2026-11-02"
    w = fp.compute(data(es), window_days=7)
    assert mid(w, "runs_started")["value"] == 1  # only the event within 7 days of the latest


def test_deterministic_same_input_same_output():
    es = run_events(1, "pA", "r1", 1)
    assert json.dumps(fp.compute(data(es)), sort_keys=True, default=str) == json.dumps(fp.compute(data(list(reversed(es)))), sort_keys=True, default=str)


def test_render_is_static_escaped_and_honest(tmp_path):
    es = [ev(1, "inner_loop.run_started", proj="<script>alert(1)</script>", run_number=1)] + [ev(2, "human_authorization", run=None, human_words_verbatim="SECRETWORDS")]
    a = fp.compute(data(es))
    h = fp.render(a, fp.compute(data(es), window_days=7), [{"title": "t<b>", "status": "open", "as_of": "d", "source": "s"}])
    assert "<script" not in h.lower().replace("default-src 'none'", "") and "alert(1)</script>" not in h
    assert "SECRETWORDS" not in h
    assert "default-src 'none'" in h and "Unavailable" in h and "Undefined" in h
    assert not re.search(r"<(script|iframe|img|link)\b", h, re.I) and "http://" not in h and "https://" not in h


def test_render_has_required_sections():
    a = fp.compute(data())
    h = fp.render(a, fp.compute(data(), window_days=7), [])
    for t in ("Executive overview", "Playbook and domain evidence", "Metric definitions and limitations", "Reliability and security blockers", "Artifact explorer", "Evidence coverage"):
        assert t in h


def test_cli_roundtrip(tmp_path):
    db = tmp_path / "f.sqlite3"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE events(event_id,event_type,occurred_at,project_id,run_id,goal_version,artifact_id,payload_json,payload_sha256)")
    c.execute("CREATE TABLE experiments(experiment_id,name,baseline_ref,candidate_ref,dataset_id,dataset_version,metrics_json,gate_json,status,created_at,approved_by,approved_at)")
    c.execute("CREATE TABLE assessments(assessment_id,case_id,artifact_id,reviewer_id,expertise,dimension,decision,confidence,evidence_json,assumptions_json,objections_json,created_at,supersedes)")
    c.execute("CREATE TABLE approvals(approval_id,subject_type,subject_id,decision,approver,rationale,created_at)")
    e = ev(1, "inner_loop.run_started", run_number=1)
    c.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)", (e["event_id"], e["event_type"], e["occurred_at"], "p1", "r1", None, None, e["payload_json"], e["payload_sha256"]))
    c.commit(); c.close()
    before = db.read_bytes()
    out, js = tmp_path / "o.html", tmp_path / "o.json"
    assert fp.main(["--db", str(db), "--out", str(out), "--json", str(js)]) == 0
    assert db.read_bytes() == before  # read-only
    assert "AI Factory performance" in out.read_text() and json.loads(js.read_text())["all"]["schema"] == fp.SCHEMA


SNAP = os.environ.get("FACTORY_PERF_SNAPSHOT")


@pytest.mark.skipif(not SNAP, reason="set FACTORY_PERF_SNAPSHOT to a FIES copy")
def test_matches_independent_sql_recompute_on_real_snapshot():
    c = sqlite3.connect(f"file:{SNAP}?mode=ro", uri=True)
    q = lambda s: c.execute(s).fetchone()[0]  # noqa: E731
    r = fp.compute(fp.load(SNAP))
    assert r["integrity"]["input_events"] == q("select count(*) from events")
    assert r["integrity"]["used_events"] == q("select count(*) from events")  # no dups/mismatch in this snapshot
    assert mid(r, "runs_started")["value"] == q("select count(distinct project_id||'/'||run_id) from events where event_type='inner_loop.run_started'")
    started_sub = q("select count(*) from (select distinct project_id,run_id from events where event_type='inner_loop.run_started') s where exists (select 1 from events e where e.event_type='inner_loop.run_submitted' and e.project_id=s.project_id and e.run_id=s.run_id)")
    assert mid(r, "run_completion")["numerator"] == started_sub
    assert mid(r, "locally_promoted")["numerator"] == q("select count(*) from events where event_type='inner_loop.evaluation_plan_submitted' and json_extract(payload_json,'$.outcome')='promoted'")
    assert mid(r, "si_check_pass")["numerator"] == q("select count(*) from events where event_type='self_improvement.check_completed' and json_extract(payload_json,'$.passed')=1")
    assert mid(r, "exp_approved")["numerator"] == q("select count(*) from experiments where approved_by is not null")
    assert mid(r, "exp_approved")["denominator"] == q("select count(*) from experiments")
    assert mid(r, "human_auth_records")["value"] == q("select count(*) from events where event_type='human_authorization'")
    assert mid(r, "independent_accepted")["value"] == 0
