from outer_loop.intelligence import evaluator_fusion as f


def view(w=390, **kw):
    v = {"viewport": {"w": w}, "document": {"w": w}, "h_overflow": False, "contrast_nodes": 0, "tiny_text_nodes": 0, "clipped_count": 0,
         "title": "T", "headings": {"h2": 3}, "buttons": {"first_name": "Go"}, "interactions": [], "page_scroll": {"scrolled_x": 0}}
    v.update(kw); return v


def art(**kw):
    return {"views": {"1280": view(1280), "390": view(390, **kw)}}


def test_clean_page_has_no_defects():
    assert f.defect_set(f.classify(art())) == set()


def test_each_class_is_confirmed_deterministically_at_threshold():
    c = f.classify(art(h_overflow=True, document={"w": 900}, contrast_nodes=3, tiny_text_nodes=10, clipped_count=1))
    assert f.defect_set(c) == set(f.CLASSES)
    assert c["overflow_h"]["status"] in ("deterministic_confirmed", "interactively_confirmed")
    assert f.defect_set(f.classify(art(contrast_nodes=2, tiny_text_nodes=9))) == set()  # sub-threshold decoys


def test_visual_false_positive_on_scroll_container_is_recorded_as_contradiction_and_not_a_defect():
    a = art(interactions=[{"kind": "scroll_container", "target": "div.wrap", "confirmed_scrollable": True}])
    c = f.classify(a, {"overflow_h": "yes", "clipped_text": "yes"})
    assert c["overflow_h"]["verdict"] == "no_defect" and c["overflow_h"]["status"] == "contradictory"
    assert "scroll container interactively confirmed" in c["overflow_h"]["contradiction"]


def test_visual_cannot_erase_a_deterministic_defect():
    c = f.classify(art(tiny_text_nodes=12), {"tiny_text": "no"})
    assert c["tiny_text"]["verdict"] == "defect" and c["tiny_text"]["status"] == "contradictory"


def test_no_probe_means_cannot_determine_not_failure():
    c = f.classify({"views": {}}, None)
    assert all(r["verdict"] == "cannot_determine" for r in c.values())
    assert f.classify({"views": {}}, {"tiny_text": "yes"})["tiny_text"]["status"] == "visually_suspected"


def test_page_level_clip_counts_as_clipped_not_overflow():
    c = f.classify(art(clipped_total=1, page_clip=True))
    assert c["clipped_text"]["verdict"] == "defect" and c["overflow_h"]["verdict"] == "no_defect"


def test_compare_pair_verdicts():
    clean, ov = f.classify(art()), f.classify(art(h_overflow=True, document={"w": 900}))
    clip = f.classify(art(clipped_total=1, page_clip=True))
    assert f.compare(ov, clean)["verdict"] == "improved"
    assert f.compare(ov, clip)["verdict"] == "rejected_apparent_improvement"
    assert f.compare(clean, ov)["verdict"] == "regression"
    assert f.compare(clean, clean)["verdict"] == "unchanged"


def test_task_answers_come_from_dom_at_widest_view():
    assert f.task_answers(art()) == {"title": "T", "h2_count": 3, "first_button_name": "Go"}


def test_first_button_is_dom_order_even_when_hidden_at_widest_view():
    a = art(); a["views"]["1280"]["buttons"] = {"first_name": "Save", "first_name_dom": "Toggle navigation"}
    assert f.task_answers(a)["first_button_name"] == "Toggle navigation"
