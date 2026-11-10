import pytest


def test_candidate_dashboard_charts_cannot_force_horizontal_overflow():
    from outer_loop.intelligence import factory_performance as fp
    assert "svg{max-width:100%;height:auto}" in fp.EXTRA_CSS
    svg = fp.delta_bars([{"generation": f"gen-{i}", "delta": 0.01 * i} for i in range(8)], "t")
    assert "viewBox" in svg and "role=img" in svg
