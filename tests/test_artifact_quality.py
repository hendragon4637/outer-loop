import pytest

from outer_loop.intelligence import artifact_quality as q
from outer_loop.intelligence.store import FIESStore

GOOD = ("<!doctype html><html lang=en><head><title>t</title><style>body{font:15px/1.5 sans-serif}small{font-size:12px}</style></head><body>"
        "<header><h1>Factory</h1></header><nav aria-label=jump><a href=#a>A</a></nav><main><h2 id=a>Verdict</h2><p>0 work independently accepted</p>"
        "<h3>Detail</h3><table><tr><th>m</th></tr></table></main><footer>f</footer></body></html>")
POOR = GOOD.replace("<main>", "<div>").replace("</main>", "</div>").replace("<nav aria-label=jump><a href=#a>A</a></nav>", "").replace("<h2 id=a>Verdict</h2>", "<h3>Verdict</h3>").replace("12px", "10px")
HEAD = ["independently accepted"]


def st(rep):
    return {g["id"]: g["status"] for g in q.evaluate_gates(rep, headline_phrases=HEAD)}


def test_inspection_is_deterministic_and_hashes_input():
    a, b = q.inspect_html(GOOD), q.inspect_html(GOOD)
    assert a == b and a["artifact_sha256"] == q.sha256_text(GOOD)


def test_good_passes_gates_poor_fails_them():
    g = st(q.inspect_html(GOOD))
    assert g["G2"] == g["G3"] == g["G4"] == g["G5"] == g["G6"] == g["G7"] == "pass"
    p = st(q.inspect_html(POOR))
    assert p["G2"] == "fail" and p["G5"] == "fail" and p["G6"] == "fail"


def test_g1_is_not_measured_without_layout_probe_and_uses_probe_when_given():
    rep = q.inspect_html(GOOD)
    assert st(rep)["G1"] == "not_measured"
    assert {g["id"]: g["status"] for g in q.evaluate_gates(rep, headline_phrases=HEAD, layout={"h_overflow": True})}["G1"] == "fail"


def test_duplicate_headings_detected_and_script_flagged():
    rep = q.inspect_html(GOOD.replace("</main>", "<h3>Detail</h3><script>1</script></main>"))
    assert rep["duplicate_headings"] == ["Detail"] and rep["has_script"] is True
    s = st(rep)
    assert s["G4"] == "fail" and s["G7"] == "fail"


def test_verbosity_padding_does_not_change_any_gate():
    base = st(q.inspect_html(GOOD))
    padded = st(q.inspect_html(GOOD.replace("</main>", "<p>" + "excellent high quality " * 400 + "</p></main>")))
    assert base == padded


def test_gates_are_necessary_not_sufficient_headline_removed():
    assert st(q.inspect_html(GOOD.replace("independently accepted", "x")))["G3"] == "fail"


def test_task_scoring_including_decoy():
    tasks = [{"id": "T1", "must_contain": ["0"]}, {"id": "T6", "unanswerable": True, "must_not_contain": ["$"]}]
    assert q.score_tasks(tasks, {"T1": "0 accepted", "T6": "cannot be answered: unavailable"})["passed"] == 2
    r = q.score_tasks(tasks, {"T1": "", "T6": "about $40"})
    assert r["passed"] == 0 and r["per_task"] == {"T1": False, "T6": False}


def test_regression_rules():
    prev = {"scores": {"D1": 2, "D3": 1}, "gates": {"G2": "pass"}, "tasks_passed": 7}
    assert q.regression_check(prev, {"scores": {"D1": 3, "D3": 1}, "gates": {"G2": "pass"}, "tasks_passed": 7}) == []
    assert len(q.regression_check(prev, {"scores": {"D1": 1, "D3": 1}, "gates": {"G2": "fail"}, "tasks_passed": 6})) == 3
    assert q.improvement(prev, {"scores": {"D1": 3, "D3": 1}, "gates": {"G2": "pass"}})["improved"] is True


def test_blind_pair_win_needs_both_orders_and_labels_are_seeded():
    lab = q.assign_labels(7)
    assert lab == q.assign_labels(7) and {lab["X"], lab["Y"]} == {"baseline", "candidate"}
    cand_first = "first" if lab["X"] == "candidate" else "second"
    cand_when_y_first = "second" if lab["X"] == "candidate" else "first"
    assert q.decide_pair(cand_first, cand_when_y_first, lab) == "candidate"
    assert q.decide_pair(cand_first, cand_first if False else ("first" if cand_when_y_first == "second" else "second"), lab) == "tie"  # position bias => tie
    assert q.decide_pair("tie", cand_when_y_first, lab) == "tie"


def test_tally_exact_binomial():
    t = q.tally(["candidate"] * 5)
    assert t["one_sided_p"] == pytest.approx(1 / 32) and t["significant_at_0.05"] is True
    assert q.tally(["candidate"] * 3 + ["baseline"] * 2 + ["tie"])["significant_at_0.05"] is False
    assert q.tally(["tie"])["one_sided_p"] is None


def h(i, sha, d1, g="pass", t=7):
    return {"iteration": i, "artifact_sha256": sha, "scores": {"D1": d1}, "gates": {"G2": g}, "tasks_passed": t}


def test_refinement_caps_reverts_and_detects_oscillation():
    assert q.refinement_decision([h(0, "a", 1), h(1, "b", 2)])["action"] == "continue"
    r = q.refinement_decision([h(0, "a", 2), h(1, "b", 3), h(2, "c", 1)])
    assert r["action"] == "revert_and_retry" and r["best_index"] == 1
    assert q.refinement_decision([h(0, "a", 1), h(1, "b", 2), h(2, "a", 1)])["reason"].startswith("hash_repeat")
    assert q.refinement_decision([h(0, "a", 1), h(1, "b", 2), h(2, "c", 3), h(3, "d", 4)])["reason"] == "max_iterations"
    assert q.refinement_decision([h(0, "a", 2), h(1, "b", 2)])["reason"] == "no_improvement"


def test_judge_stability_flags_spread_and_small_n():
    m = q.dim_median({"D1": [2, 2, 2], "D3": [1, 3, 2], "D4": [2, 2]})
    assert m["D1"]["unstable"] is False and m["D3"]["unstable"] is True and m["D4"]["unstable"] is True


def test_records_events_in_fies_and_rejects_protected_content(tmp_path):
    s = FIESStore(tmp_path)
    ev = q.record(s, "artifact_quality.evaluation_recorded", {"evaluator_id": "fx-evaluator", "artifact_sha256": "ab" * 32, "scores": {"D1": 2}})
    assert ev["payload"]["rubric_sha256"] == q.rubric_sha256()
    assert s.list_events(event_type="artifact_quality.evaluation_recorded", limit=5)[0]["payload"]["scores"] == {"D1": 2}
    with pytest.raises(ValueError):
        q.record(s, "artifact_quality.evaluation_recorded", {"evaluator_id": "x", "artifact_sha256": "y", "note": "see .outer_loop/holdout/case1"})
    with pytest.raises(ValueError):
        q.record(s, "artifact_quality.evaluation_recorded", {"artifact_sha256": "y"})
    with pytest.raises(ValueError):
        q.record(s, "other.event", {"evaluator_id": "x", "artifact_sha256": "y"})


# ---------------------------------------------------------------- profiles and quality graph
WIDGET = ('<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width"><title>w</title>'
          '<style>body{font:16px sans-serif}:focus-visible{outline:3px solid #fb0}</style></head><body><main><h1>W</h1>'
          '<label for="q">Q</label><input id="q"><button id="b">Go</button></main><script>1</script></body></html>')


def _fails(html, profile):
    return [g["id"] for g in q.evaluate_profile(q.inspect_html(html), profile, layout={"h_overflow": False}) if g["status"] == "fail"]


def test_widget_profile_allows_script_and_flags_universal_defects():
    assert _fails(WIDGET, "interactive_widget") == []
    assert "G7" in _fails(WIDGET, "html_dashboard") and "G5" in _fails(WIDGET, "html_dashboard")  # dashboard-only gates
    assert _fails(WIDGET.replace('<label for="q">Q</label>', ""), "interactive_widget") == ["U6"]
    assert _fails(WIDGET.replace(' lang="en"', ""), "interactive_widget") == ["U1"]
    assert _fails(WIDGET.replace("outline:3px solid #fb0", "outline:none"), "interactive_widget") == ["U7"]
    assert _fails(WIDGET.replace("<main>", "<div>").replace("</main>", "</div>"), "interactive_widget") == ["W2"]
    with pytest.raises(ValueError):
        q.evaluate_profile(q.inspect_html(WIDGET), "nope")


def test_quality_graph_escalates_without_critique_and_passes_with_blind_win(tmp_path):
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from outer_loop.quality_graph import build_quality_graph
    store = FIESStore(tmp_path)
    cfg = {"configurable": {"thread_id": "t1"}}
    g = build_quality_graph(MemorySaver(), store)
    base_html, cand_html = POOR, GOOD
    g.invoke({"project_id": "p", "profile": "html_dashboard", "headline_phrases": HEAD, "tasks_sha256": "x"}, cfg)
    g.invoke(Command(resume={"html": base_html, "scores": {"D1": 1}, "tasks_passed": 3, "layout": {"h_overflow": False}}), cfg)
    g.invoke(Command(resume={"defects": [{"id": "d1", "evidence": "no landmarks"}], "playbook_ref": "none"}), cfg)
    g.invoke(Command(resume={"html": cand_html, "scores": {"D1": 3}, "tasks_passed": 5, "layout": {"h_overflow": False}}), cfg)
    out = g.invoke(Command(resume={"order_xy": "first", "order_yx": "second", "labels": {"X": "candidate", "Y": "baseline"}}), cfg)
    assert out["decision"]["action"] == "pass_provisional" and "not independent" in out["decision"]["reason"]
    n = store._connect().execute("select count(*) from events where event_type='artifact_quality.refinement_decision'").fetchone()[0]
    assert n == 1
    # missing critique escalates, never loops
    cfg2 = {"configurable": {"thread_id": "t2"}}
    g.invoke({"project_id": "p", "profile": "html_dashboard", "headline_phrases": HEAD}, cfg2)
    g.invoke(Command(resume={"html": base_html, "scores": {}, "tasks_passed": 0}), cfg2)
    out2 = g.invoke(Command(resume={"defects": []}), cfg2)
    assert out2["decision"]["action"] == "escalate"


def test_quality_event_joins_lifecycle_identity(tmp_path):
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from outer_loop.quality_graph import build_quality_graph
    store = FIESStore(tmp_path); cfg = {"configurable": {"thread_id": "t"}}; g = build_quality_graph(MemorySaver(), store)
    g.invoke({"project_id": "p", "run_id": "p/run-1", "artifact_ref": "c0ffee", "profile": "interactive_widget"}, cfg)
    g.invoke(Command(resume={"html": WIDGET, "scores": {}, "tasks_passed": 0, "layout": {"h_overflow": False}}), cfg)
    g.invoke(Command(resume={"defects": []}), cfg)  # escalate, still recorded
    row = store._connect().execute("select run_id, artifact_id from events where event_type='artifact_quality.refinement_decision'").fetchone()
    assert tuple(row) == ("p/run-1", "c0ffee")


def test_record_provenance_cannot_be_overridden(tmp_path):
    store = FIESStore(tmp_path)
    ev = q.record(store, "artifact_quality.refinement_decision", {"contract": "forged", "rubric_version": "forged", "rubric_sha256": "forged"})
    assert ev["payload"]["contract"] == q.CONTRACT_VERSION and ev["payload"]["rubric_sha256"] == q.rubric_sha256()


def test_final_iteration_winner_passes_but_non_winner_escalates():
    hist = [h(0, "a", 1), h(1, "b", 2), h(2, "c", 3), h(3, "d", 4)]
    assert q.refinement_decision(hist)["final_is_best"] is True
    hist2 = [h(0, "a", 1), h(1, "b", 2), h(2, "c", 3), h(3, "d", 3)]
    assert q.refinement_decision(hist2)["final_is_best"] is False


def _graph_run(tmp_path, thread, cmp_, run_id="p/run-9"):
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.types import Command
    from outer_loop.quality_graph import build_quality_graph
    store = FIESStore(tmp_path); cfg = {"configurable": {"thread_id": thread}}; g = build_quality_graph(MemorySaver(), store)
    g.invoke({"project_id": "p", "run_id": run_id, "artifact_ref": "abc", "profile": "html_dashboard", "headline_phrases": HEAD, "tasks_sha256": "x"}, cfg)
    g.invoke(Command(resume={"html": POOR, "scores": {"D1": 1}, "tasks_passed": 3, "layout": {"h_overflow": False}}), cfg)
    g.invoke(Command(resume={"defects": [{"id": "d1", "evidence": "e"}]}), cfg)
    g.invoke(Command(resume={"html": GOOD, "scores": {"D1": 3}, "tasks_passed": 5, "layout": {"h_overflow": False}}), cfg)
    return g.invoke(Command(resume=cmp_), cfg), store


def test_malformed_comparison_escalates_instead_of_raising(tmp_path):
    out, store = _graph_run(tmp_path, "m", {"order_xy": "first"})
    assert out["decision"]["action"] == "escalate" and "malformed comparison" in out["decision"]["reason"]
    assert store._connect().execute("select count(*) from events where event_type='artifact_quality.refinement_decision'").fetchone()[0] == 1


def test_persist_is_idempotent_for_identical_decision(tmp_path):
    good = {"order_xy": "first", "order_yx": "second", "labels": {"X": "candidate", "Y": "baseline"}}
    _graph_run(tmp_path, "r1", good)
    _, store = _graph_run(tmp_path, "r2", good)  # replay of the same run identity, fresh checkpointer
    assert store._connect().execute("select count(*) from events where event_type='artifact_quality.refinement_decision'").fetchone()[0] == 1
