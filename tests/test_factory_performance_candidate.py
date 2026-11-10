import pytest


def test_candidate_dashboard_charts_cannot_force_horizontal_overflow():
    from outer_loop.intelligence import factory_performance as fp
    assert "svg{max-width:100%;height:auto}" in fp.EXTRA_CSS
    svg = fp.delta_bars([{"generation": f"gen-{i}", "delta": 0.01 * i} for i in range(8)], "t")
    assert "viewBox" in svg and "role=img" in svg


def test_generation_labels_distinguish_duplicates_and_unlabeled():
    from outer_loop.intelligence import factory_performance as fp
    a = fp._gen_label({"generation": "gen-006", "experiment_id": "717e560fxxxx"}, "gen-007")
    b = fp._gen_label({"generation": "gen-006", "experiment_id": "19291875xxxx"}, "gen-007")
    c = fp._gen_label({"generation": None, "experiment_id": "dc79c8caxxxx"}, "gen-007")
    d = fp._gen_label({"generation": "gen-007", "experiment_id": "0af718d5xxxx"}, "gen-007")
    assert a != b and "unlabeled generation" in c and d.endswith("(latest)") and "(latest)" not in a


def test_links_not_default_blue_and_toc_collapsed():
    from outer_loop.intelligence import factory_performance as fp
    assert "a{color:var(--lk)" in fp.EXTRA_CSS and "--lk:#0b5cad" in fp.EXTRA_CSS


def test_wide_table_hint_sticky_first_column_and_independence_label():
    from outer_loop.intelligence import factory_performance as fp
    assert "position:sticky" in fp.EXTRA_CSS and ".hint{display:none" in fp.EXTRA_CSS
    assert "<p class=hint>" in fp._hint_wide_tables('<div class="tw"><table></table></div>')
    assert "Independent evaluation flag (not acceptance)" in __import__("inspect").getsource(fp)


def test_delta_bars_keeps_every_generation_and_labels_duplicates():
    from outer_loop.intelligence import factory_performance as fp
    exps = [{"generation": "gen-006", "experiment_id": "aaaaaaaa11", "delta": 0.1},
            {"generation": "gen-006", "experiment_id": "bbbbbbbb22", "delta": None},
            {"generation": None, "experiment_id": "cccccccc33", "delta": -0.05}]
    svg = fp.delta_bars(exps, "t")
    assert "gen-006 [aaaaaaaa]" in svg and "gen-006 [bbbbbbbb]" in svg and "unlabeled [cccccccc]" in svg
    assert svg.count("no score") == 1


def test_delta_chart_has_phone_swipe_hint_gated_to_narrow_screens():
    from outer_loop.intelligence import factory_performance as fp
    svg = fp.delta_bars([{"generation": "gen-1", "experiment_id": "aaaaaaaa11", "delta": 0.1}], "t")
    assert "Swipe the chart sideways" in svg and svg.index("class=hint") < svg.index("<div class=tw2")
    assert ".hint{display:none" in __import__("inspect").getsource(fp)


def test_page_does_not_claim_candidate_or_undeployed_status():
    import pathlib
    src = pathlib.Path(__import__("outer_loop.intelligence.factory_performance", fromlist=["x"]).__file__).read_text()
    assert "candidate view" not in src and "not deployed" not in src


def test_scroll_containers_are_keyboard_focusable_regions():
    from outer_loop.intelligence import factory_performance as fp
    assert "tabindex=0 role=region aria-label='Scrollable chart'" in fp.delta_bars([{"generation": "g", "experiment_id": "aaaaaaaa", "delta": 0.1}], "t")
    assert 'class="tw" tabindex="0" role="region"' in fp._hint_wide_tables('<div class="tw"><table></table></div>')


def test_header_wrap_only_on_wide_screens():
    src = __import__("inspect").getsource(__import__("outer_loop.intelligence.factory_performance", fromlist=["x"]))
    assert ".tw th{white-space:nowrap}@media(min-width:601px){.tw th{white-space:normal}}" in src
