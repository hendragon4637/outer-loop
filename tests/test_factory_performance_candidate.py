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
