"""Native visual benchmark checks without rendering or using production GUI."""
from __future__ import annotations

import hashlib

import pytest

from outer_loop import raib_visual_benchmark as visual
from outer_loop.raib_benchmark import png_bytes


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _case(tmp_path, expected=None, *, golden=False):
    root = tmp_path / "visual"
    root.mkdir()
    source = b'{"$schema":"https://vega.github.io/schema/vega/v5.json"}'
    img = png_bytes([200, 50, 60])
    (root / "input.json").write_bytes(source)
    (root / "actual.png").write_bytes(img)
    if golden:
        (root / "gold.png").write_bytes(img)
    row = {
        "case_id": "pie-chart-fixture",
        "source_file": "input.json", "source_sha256": sha(source),
        "rendered_png": "actual.png", "render_sha256": expected or sha(img),
        "renderer_id": "vl-convert", "renderer_version": "1.9.0",
        "recipe_sha256": "a" * 64,
    }
    if golden:
        row.update({"golden_png": "gold.png", "golden_sha256": sha(img)})
    return root, row


def test_provenance_pass_does_not_assert_visual_fidelity(tmp_path):
    root, row = _case(tmp_path)
    result = visual.audit_case(root, row)
    assert result["status"] == "PROVENANCE_CHECK_PASS_FIDELITY_UNVERIFIED"
    assert result["pixel_comparison"]["status"] == "NOT_TESTED_NO_VETTED_GOLD"
    assert result["human_fidelity"] == "NOT_INDEPENDENTLY_VERIFIED"


def test_wrong_output_hash_fails_closed(tmp_path):
    root, row = _case(tmp_path, expected="0" * 64)
    observed = visual.audit_case(root, row)
    assert observed["checks"]["render_sha256_match"] is False
    assert observed["status"] == "PROVENANCE_CHECK_FAIL"


def test_external_or_symlink_evidence_rejected(tmp_path):
    root, row = _case(tmp_path)
    row["rendered_png"] = "../external.png"
    with pytest.raises(ValueError, match="outside"):
        visual.audit_case(root, row)
    path = root / "alias.png"
    path.symlink_to(root / "actual.png")
    row["rendered_png"] = "alias.png"
    with pytest.raises(ValueError, match="symlink"):
        visual.audit_case(root, row)


def test_gold_png_comparison_is_only_pixel_evidence(tmp_path):
    pytest.importorskip("PIL")
    root, row = _case(tmp_path, golden=True)
    record = visual.audit_case(root, row)
    assert record["pixel_comparison"]["status"] == "PIXEL_COMPARISON"
    assert record["pixel_comparison"]["normalized_mae"] == 0
    assert record["pixel_comparison"]["exact_pixel_ratio"] == 1
    assert record["status"] == "PROVENANCE_CHECK_PASS_FIDELITY_UNVERIFIED"
    assert record["gui_rendering"] == "NOT_AUTHENTICATED_BY_OFFLINE_VALIDATOR"


def test_audit_manifest_requires_cases(tmp_path):
    root, row = _case(tmp_path)
    with pytest.raises(ValueError, match="1..30"):
        visual.audit(root, {"schema_version": "raib-visual-benchmark.v1", "cases": []})
    result = visual.audit(root, {"schema_version": "raib-visual-benchmark.v1",
                                 "cases": [row]})
    assert result["status"] == "PROVENANCE_ONLY_PASS_FIDELITY_NOT_VERIFIED"
    assert result["independent_human_review"] == "NOT_TESTED"
