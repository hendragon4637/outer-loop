"""AQ-006B: artifact-quality/2 score policy. Legacy semantics stay covered by tests/test_artifact_quality.py (unchanged)."""
import copy

from outer_loop.intelligence import artifact_quality as q
from outer_loop.intelligence.store import FIESStore

PID = "ui-behavior/1"
POL = q.SCORE_POLICIES[PID]
EV = {"id": "aq006b-test", "version": "1", "sha256": "0" * 64}
GOOD = ("<!doctype html><html lang=en><head><title>t</title><meta name=viewport content='width=device-width'><style>body{font:15px/1.5 sans-serif}</style></head><body>"
        "<main><h1>App</h1><button>Go</button></main></body></html>")


def dims(**kw):
    return {k: {"passed": p, "total": t} for k, (p, t) in kw.items()}


def h(i, sha, d, gates=None, ev=EV):
    return {"iteration": i, "artifact_sha256": sha, "scores": {"clean_gates": 10}, "gates": gates or {"U1": "pass"}, "tasks_passed": 15, "dimensions": d, "evaluator": ev}


BASE = dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(3, 3), keyboard=(4, 5), cross=(3, 5))


def test_legacy_rules_unchanged_without_policy():
    # same gates and same tasks_passed: legacy cannot see a behaviour/cross gain
    a, b = h(0, "a", BASE), h(1, "b", dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(3, 3), keyboard=(4, 5), cross=(5, 5)))
    assert q.refinement_decision([a, b])["reason"] == "no_improvement"


def test_v2_recognises_secondary_gain_when_no_primary_loss():
    a, b = h(0, "a", BASE), h(1, "b", dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(3, 3), keyboard=(5, 5), cross=(5, 5)))
    imp = q.improvement_v2(a, b, POL)
    assert imp["improved"] and imp["composite_gain"] >= POL["min_improvement"]
    assert q.refinement_decision([a, b], policy=POL)["action"] == "continue"


def test_v2_primary_regression_rejects_even_with_secondary_gain():
    a = h(0, "a", BASE)
    b = h(1, "b", dims(functional=(8, 8), interaction=(4, 4), error_states=(1, 2), accessibility=(3, 3), keyboard=(5, 5), cross=(5, 5)))
    r = q.refinement_decision([a, b], policy=POL)
    assert r["action"] == "revert_and_retry" and "primary group error_states" in r["rejected"][0]


def test_v2_secondary_drop_within_tolerance_allowed_but_beyond_rejected():
    a = h(0, "a", BASE)
    ok = h(1, "b", dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(3, 3), keyboard=(4, 5), cross=(5, 5)))
    assert not q.regression_check_v2(a, ok, POL)
    bad = h(1, "c", dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(1, 3), keyboard=(5, 5), cross=(5, 5)))
    assert q.regression_check_v2(a, bad, POL)


def test_v2_structural_gate_regression_and_defective_candidate_rejected():
    a = h(0, "a", BASE, {"U1": "pass", "U7": "pass"})
    n = h(1, "n", dims(functional=(2, 8), interaction=(1, 4), error_states=(0, 2), accessibility=(1, 3), keyboard=(1, 5), cross=(1, 5)), {"U1": "pass", "U7": "fail"})
    r = q.refinement_decision([a, n], policy=POL)
    assert r["action"] == "revert_and_retry" and any("gate U7" in x for x in r["rejected"])


def test_v2_insufficient_evidence_cannot_be_promoted():
    a = h(0, "a", BASE)
    for bad in (h(1, "b", {}), h(1, "b", dims(functional=(8, 8))), h(1, "b", BASE, ev=None),
                h(1, "b", {k: {"abstain": True} for k in BASE})):
        r = q.refinement_decision([a, bad], policy=POL)
        assert r["action"] == "stop" and r["reason"] == "insufficient_evidence", r


def test_v2_abstention_in_both_is_excluded_not_counted_as_failure():
    base = copy.deepcopy(BASE); base["cross"] = {"abstain": True}
    cand = dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(3, 3), keyboard=(5, 5)); cand["cross"] = {"abstain": True}
    assert q.improvement_v2(h(0, "a", base), h(1, "b", cand), POL)["improved"]


def test_v2_correlated_dimensions_share_a_group_and_are_not_double_counted():
    pol = copy.deepcopy(POL)
    pol["dimensions"]["keyboard"]["group"] = "cross"      # declared correlated: pooled into ONE group
    c = q.composite_v2(dims(functional=(1, 1), keyboard=(1, 5), cross=(5, 5)), pol)
    assert c["by_group"]["cross"] == 6 / 10 and "keyboard" not in c["by_group"]


def test_policy_hash_changes_with_content_and_is_stable():
    assert q.policy_sha256(PID) == q.policy_sha256(PID)
    q.SCORE_POLICIES["tmp/1"] = {**copy.deepcopy(POL), "min_improvement": 0.5}
    try:
        assert q.policy_sha256("tmp/1") != q.policy_sha256(PID)
    finally:
        del q.SCORE_POLICIES["tmp/1"]


def _run(tmp_path, thread, base_sub, cand_sub, cmp_, policy_sha=None, pid=PID, run_id="p/run-v2"):
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from outer_loop.quality_graph import build_quality_graph
    store = FIESStore(tmp_path); cfg = {"configurable": {"thread_id": thread}}; g = build_quality_graph(MemorySaver(), store)
    g.invoke({"project_id": "p", "run_id": run_id, "artifact_ref": "abc", "profile": "interactive_widget", "tasks_sha256": "x",
              "policy_id": pid, "policy_sha256": policy_sha or q.policy_sha256(PID)}, cfg)
    g.invoke(Command(resume={"html": GOOD, "layout": {"h_overflow": False}, **base_sub}), cfg)
    g.invoke(Command(resume={"defects": [{"id": "d", "evidence": "e"}], "playbook_ref": "pb"}), cfg)
    g.invoke(Command(resume={"html": GOOD + "<!--c-->", "layout": {"h_overflow": False}, **cand_sub}), cfg)
    return g.invoke(Command(resume=cmp_), cfg), store


WIN = {"order_xy": "first", "order_yx": "second", "labels": {"X": "candidate", "Y": "baseline"}}
B = {"dimensions": BASE, "evaluator": EV}
C = {"dimensions": dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(3, 3), keyboard=(5, 5), cross=(5, 5)), "evaluator": EV}


def _n(store):
    return store._connect().execute("select count(*) from events where event_type='artifact_quality.refinement_decision'").fetchone()[0]


def test_graph_v2_passes_provisional_records_policy_and_provenance(tmp_path):
    out, store = _run(tmp_path, "t", B, C, WIN)
    assert out["decision"]["action"] == "pass_provisional" and out["decision"]["policy"]["id"] == PID
    ev = store.list_events(event_type="artifact_quality.refinement_decision", limit=5)[0]["payload"]
    assert ev["policy_id"] == PID and ev["policy_sha256"] == q.policy_sha256(PID) and ev["history"][0]["evaluator"] == EV
    assert "FR-001" in out["decision"]["independent_review"]


def test_graph_v2_idempotent_replay_and_negative_control(tmp_path):
    _run(tmp_path, "a", B, C, WIN)
    _, store = _run(tmp_path, "b", B, C, WIN)
    assert _n(store) == 1
    worse = {"dimensions": dims(functional=(3, 8), interaction=(1, 4), error_states=(0, 2), accessibility=(3, 3), keyboard=(2, 5), cross=(1, 5)), "evaluator": EV}
    out, _ = _run(tmp_path / "n", "n", B, worse, {"order_xy": "second", "order_yx": "first", "labels": {"X": "candidate", "Y": "baseline"}}, run_id="p/run-n")
    assert out["decision"]["action"] == "reject"


def test_graph_v2_submission_cannot_set_policy_and_bad_sha_escalates(tmp_path):
    out, _ = _run(tmp_path, "o", B, {**C, "policy": {"min_improvement": -1}, "weights": {"primary": 0}}, WIN)
    assert out["decision"]["action"] == "escalate" and "policy keys" in out["decision"]["reason"]
    out2, _ = _run(tmp_path / "s", "s", B, C, WIN, policy_sha="0" * 64, run_id="p/run-s")
    assert out2["decision"]["action"] == "escalate" and "sha256 mismatch" in out2["decision"]["reason"]
    out3, _ = _run(tmp_path / "u", "u", B, C, WIN, pid="nope/1", run_id="p/run-u")
    assert out3["decision"]["action"] == "escalate" and "unknown policy" in out3["decision"]["reason"]


def test_graph_v2_missing_dimensions_escalates_insufficient_evidence(tmp_path):
    out, _ = _run(tmp_path, "m", B, {"dimensions": {}, "evaluator": EV}, WIN)
    assert out["decision"]["action"] == "escalate" and "insufficient_evidence" in out["decision"]["reason"]


def test_graph_legacy_payload_has_no_policy_fields(tmp_path):
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from outer_loop.quality_graph import build_quality_graph
    store = FIESStore(tmp_path); cfg = {"configurable": {"thread_id": "l"}}; g = build_quality_graph(MemorySaver(), store)
    g.invoke({"project_id": "p", "run_id": "p/run-l", "profile": "interactive_widget", "tasks_sha256": "x"}, cfg)
    g.invoke(Command(resume={"html": GOOD, "scores": {"clean_gates": 1}, "tasks_passed": 1, "layout": {"h_overflow": False}}), cfg)
    g.invoke(Command(resume={"defects": [{"id": "d", "evidence": "e"}]}), cfg)
    g.invoke(Command(resume={"html": GOOD + "<!--c-->", "scores": {"clean_gates": 2}, "tasks_passed": 2, "layout": {"h_overflow": False}}), cfg)
    g.invoke(Command(resume=WIN), cfg)
    p = store.list_events(event_type="artifact_quality.refinement_decision", limit=5)[0]["payload"]
    assert "policy_id" not in p and set(p["history"][0]) == {"iteration", "artifact_sha256", "gates", "tasks_passed"}


# ---- security-review regressions (F1-F4, F5)
def test_policy_sha_is_pinned_to_a_literal_so_code_drift_is_visible():
    assert q.policy_sha256(PID) == "5d92671daf22d907c2e07ff2285b98f620bec3f23128bf5af422f7cedbbb2b3a"


def _bad(**kw):
    d = copy.deepcopy(BASE); d.update(kw); return h(1, "b", d)


def test_v2_forged_or_malformed_counts_never_improve():
    a = h(0, "a", BASE)
    for forged in ({"functional": {"passed": 1000, "total": 8}}, {"functional": {"passed": "8", "total": 8}}, {"functional": {"passed": float("nan"), "total": 8}},
                   {"functional": {"passed": True, "total": 8}}, {"functional": {"passed": -1, "total": 8}}, {"functional": {"passed": 9, "total": 8}}):
        r = q.refinement_decision([a, _bad(**forged)], policy=POL)
        assert r["action"] in ("stop", "revert_and_retry") and r.get("reason") != "improving", (forged, r)


def test_v2_total_check_count_must_match_frozen_task_set():
    a = h(0, "a", BASE)
    small = dims(functional=(1, 1), interaction=(1, 1), error_states=(1, 1), accessibility=(1, 1), keyboard=(1, 1), cross=(1, 1))
    r = q.refinement_decision([a, h(1, "b", small)], policy=POL)
    assert r["action"] == "stop" and r["reason"] == "insufficient_evidence"


def test_v2_evaluator_must_be_structured_and_baseline_is_checked_too():
    for ev in ("anything", {"x": 1}, {"id": "a", "version": "1", "sha256": "zz"}, {"id": "a" * 500, "version": "1", "sha256": "0" * 64}):
        assert q.refinement_decision([h(0, "a", BASE), h(1, "b", BASE, ev=ev)], policy=POL)["reason"] == "insufficient_evidence"
        assert q.refinement_decision([h(0, "a", BASE, ev=ev), h(1, "b", BASE)], policy=POL)["reason"] == "insufficient_evidence"


def test_v2_secondary_drift_is_bounded_against_frozen_baseline():
    b0 = dims(functional=(8, 8), accessibility=(10, 10), keyboard=(10, 10))
    s1 = dims(functional=(8, 8), accessibility=(8, 10), keyboard=(10, 10))
    s2 = dims(functional=(8, 8), accessibility=(6, 10), keyboard=(10, 10))
    # each step alone is within the 0.2 tolerance; cumulatively s2 is 0.4 below the frozen baseline
    assert not q.regression_check_v2(h(1, "s1", s1), h(2, "s2", s2), POL)
    r = q.refinement_decision([h(0, "a", b0), h(1, "s1", dims(functional=(8, 8), accessibility=(10, 10), keyboard=(10, 10), cross=(5, 5))), h(2, "s2", s2)], policy=POL)
    assert r["action"] != "continue"


def test_v2_fixed_gate_cannot_mask_behaviour_loss():
    a = h(0, "a", BASE, {"U1": "fail"})
    b = h(1, "b", dims(functional=(8, 8), interaction=(4, 4), error_states=(2, 2), accessibility=(3, 3), keyboard=(3, 5), cross=(3, 5)), {"U1": "pass"})
    assert not q.improvement_v2(a, b, POL)["improved"]
