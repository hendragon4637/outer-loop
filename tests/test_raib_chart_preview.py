"""Security checks for the bounded chart preprocessing entry point."""
import json

import pytest

from outer_loop.raib_chart_preview import _spec


@pytest.mark.parametrize("format", ["vega", "vega-lite"])
def test_identifies_schema(format):
    data = {"$schema": f"https://vega.github.io/schema/{format}/v5.json",
            "data": {"values": [{"x": 1, "y": 2}]}}
    assert _spec(json.dumps(data).encode()) == (data, format)


@pytest.mark.parametrize("url", ["https://example.com/data.json", "file:///etc/passwd",
                                "../../secret.json", "data/cars.json"])
def test_rejects_unmounted_dependencies(url):
    chart = {"$schema": "https://vega.github.io/schema/vega-lite/v5.json",
             "layer": [{"data": {"url": url}}]}
    with pytest.raises(ValueError, match="external chart dependencies"):
        _spec(json.dumps(chart).encode())


@pytest.mark.parametrize("data", [b"{bad", b"[]", b"{}", b" " * (1024 * 1024 + 1)])
def test_malformed_or_unsupported(data):
    with pytest.raises(ValueError):
        _spec(data)
