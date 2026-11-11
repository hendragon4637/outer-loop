import importlib.util, json, pathlib
_p = pathlib.Path(__file__).resolve().parents[1] / "tools" / "aq005"
_spec = importlib.util.spec_from_file_location("aq005_score", _p / "score.py"); S = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(S)
T = json.load(open(_p / "tasks.json")); TASK = T["tasks"][2]

def view(**kw):
    v = {"h_overflow": False, "page_clip": False, "clipped_total": 0, "small_text_nodes": 0, "min_font_px": 14, "contrast_nodes": 0, "axe": [], "buttons": {"unnamed": 0},
         "small_targets": 0, "external_requests_blocked_count": 0, "interactions": []}
    v.update(kw); return v

def rec(**kw): return {"views": {"1280": view(), "390": view(**kw)}}
EXTRA = {"unlabeled_controls": 0, "focus_missing": 0, "text": "Frequently asked questions How do I reset my password? Can I change plans later?",
         "counts": {"h1": 1, "expandable": 6, "lang": "en", "title": "Help center"}}

def test_clean_passes_all():
    ev = S.evaluate(TASK, rec(), EXTRA); assert all(ok for ok, _ in ev.values())

def test_each_defect_trips_its_gate():
    cases = [("G1", rec(h_overflow=True), EXTRA), ("G2", rec(clipped_total=1), EXTRA), ("G3", rec(small_text_nodes=2), EXTRA), ("G4", rec(contrast_nodes=1), EXTRA),
             ("G5", rec(axe=[{"id": "x", "impact": "serious", "nodes": 1}]), EXTRA), ("G6", rec(buttons={"unnamed": 1}), EXTRA), ("G7", rec(small_targets=3), EXTRA),
             ("G8", rec(), {**EXTRA, "focus_missing": 1}), ("G9", rec(), {**EXTRA, "text": ""}), ("G10", rec(external_requests_blocked_count=1), EXTRA)]
    for g, r, e in cases:
        ev = S.evaluate(TASK, r, e); assert not ev[g][0], g
        assert [k for k in S.GATES if not ev[k][0]] == [g], (g, ev)

def test_contrast_not_double_counted_in_g5():
    ev = S.evaluate(TASK, rec(axe=[{"id": "color-contrast", "impact": "serious", "nodes": 2}], contrast_nodes=2), EXTRA)
    assert ev["G5"][0] and not ev["G4"][0]

def test_summary_and_unlabeled():
    ev = S.evaluate(TASK, rec(), {**EXTRA, "unlabeled_controls": 2}); s = S.summarize(TASK, ev, T["heldout_gates"])
    assert s["failed"] == ["G6"] and s["pass_count"] == 9 and not s["heldout_pass"] and not s["all_pass"]
