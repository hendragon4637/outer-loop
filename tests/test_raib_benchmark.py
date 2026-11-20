"""Offline RAIB benchmark golden-metric, safety and report regression tests."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from outer_loop import raib_benchmark as bench


def test_relevance_metrics_perfect_ranking_and_zero_relevance():
    grades = {"a": 3, "b": 2, "c": 1}
    observed = bench.relevance_at_k(["a", "b", "c"], grades, k=3)
    assert observed["ndcg_at_k"] == pytest.approx(1.0)
    assert observed["recall_at_k"] == 1
    assert observed["precision_at_k"] == 1
    assert observed["mrr_at_k"] == 1
    less = bench.relevance_at_k(["c", "b", "a"], grades, k=3)
    assert 0 < less["ndcg_at_k"] < 1
    assert less["recall_at_k"] == 1
    assert bench.relevance_at_k(["irrelevant"], grades, k=3)["mrr_at_k"] == 0
    zero = bench.relevance_at_k([], {}, k=3)
    assert zero["ndcg_at_k"] is None
    assert zero["recall_at_k"] is None
    assert zero["has_judged_relevance"] is False
    assert bench.relevance_at_k(["wrong"], {}, k=3)["unexpected_hits"] == 1
    with pytest.raises(ValueError, match="duplicate"):
        bench.relevance_at_k(["a", "a"], grades, k=3)
    with pytest.raises(ValueError, match="graded"):
        bench.relevance_at_k(["a"], {"a": 4}, k=3)


def test_png_fixture_is_actual_valid_dimensions():
    data = bench.png_bytes([25, 60, 100])
    assert bench._png_header(data) == (48, 48)
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    with pytest.raises(ValueError):
        bench._png_header(b"not a png")
    with pytest.raises(ValueError):
        bench.png_bytes([300, 1, 2])


def test_fixture_corpus_qrels_and_safety_policy():
    c = bench._load_corpus()
    assert len(c["queries"]) >= 4
    assert c["threshold_policy"]["qualitative_pilot_scope"] == "SYNTHETIC_ONLY"
    assert c["threshold_policy"]["latency_regression_policy"] == "OBSERVE_ONLY_UNTIL_SAME_HOST_BASELINE"
    assert {case["category"] for case in c["queries"]} >= {
        "UI/UX", "Dashboard Analytics", "Character Animation"}
    assert any(case["expected_gap"] for case in c["queries"])


def test_real_isolated_cas_retrieval_visual_evidence_pilot(tmp_path, monkeypatch):
    # This integration path runs real RAIB modules and SQLite in a fresh
    # tmp_path; no real Plannotator, browser, native renderer or production data.
    monkeypatch.delenv("OUTER_LOOP_MCP_BASE_DIR", raising=False)
    c = bench._load_corpus()
    ids, provenance = bench.seed_corpus(tmp_path, c)
    assert len(ids) == len(c["samples"]) + len(c["legacy_previews"])
    from outer_loop.raib_vnext import RAIBPackages
    packages = RAIBPackages(tmp_path / "reference_bank")
    for sample in c["samples"]:
        assert packages.verify(ids[sample["id"]])["verified"] == 1
        assert packages.get(ids[sample["id"]])["quality_status"] == "PENDING"
    result = bench._run_benchmark(tmp_path, c, ids, provenance)
    assert len(result["queries"]) == len(c["queries"])
    assert result["retrieval"]["positive_category_hit_rate"] >= 0.75
    assert result["retrieval"]["expected_gap_accuracy"] == 1
    assert result["source_hash_integrity"] == 1
    assert result["unauthorized_quality_promotions"] == 0
    visual = result["visual_evidence"]
    assert visual["attachment_category_coverage"] == 1
    assert visual["hash_integrity"] == 1
    assert visual["provenance_completeness"] == 1
    assert visual["human_fidelity"] == "NOT_TESTED"
    assert visual["gui_verified"] is False
    assert all(result["security"].values())


def test_benchmark_gate_does_not_claim_real_quality():
    c = bench._load_corpus()
    observed = {
        "retrieval": {
            "macro_ndcg_at_3": 1.0,
            "macro_recall_at_3": 1.0,
            "positive_category_hit_rate": 1.0,
            "expected_gap_accuracy": 1.0,
        },
        "visual_evidence": {
            "attachment_category_coverage": 1.0, "hash_integrity": 1.0,
            "provenance_completeness": 1.0,
        },
        "source_hash_integrity": 1.0,
        "unauthorized_quality_promotions": 0,
        "security": {"unlicensed_ingestion_rejected": True,
                     "external_chart_data_rejected": True,
                     "approved_only_excludes_pending": True},
    }
    accepted = bench.evaluate_policy(observed, c["threshold_policy"])
    assert accepted["pass"]
    assert accepted["scope"] == "SYNTHETIC_ONLY"
    observed["visual_evidence"]["attachment_category_coverage"] = 0
    assert not bench.evaluate_policy(observed, c["threshold_policy"])["pass"]


def test_comparison_requires_same_hardware_and_corpus(tmp_path):
    report = {"schema_version": "raib-benchmark-report.v1",
              "corpus_sha256": "a" * 64,
              "hardware": {"python": "3.11", "system": "Linux"},
              "latency": {"p95_ms": 20}}
    assert bench._baseline_comparison(report, None)["status"] == "NO_SAME_HOST_BASELINE"
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps(report), encoding="utf-8")
    result = bench._baseline_comparison(report, str(base))
    assert result["status"] == "COMPARABLE_OBSERVATION"
    assert result["latency_gate"] == "OBSERVE_ONLY"
    report["corpus_sha256"] = "b" * 64
    assert bench._baseline_comparison(report, str(base))["status"] == "INCOMPARABLE"


def test_output_dir_requires_fresh_external_path(tmp_path):
    target = tmp_path / "benchmark-results"
    assert bench._output_directory(str(target)) == target
    with pytest.raises(FileExistsError):
        bench._output_directory(str(target))
    with pytest.raises(ValueError):
        bench._output_directory(str(Path(__file__).resolve().parents[1] / "bench-run"))


def test_report_always_marks_live_gui_and_native_fidelity_unverified(monkeypatch, tmp_path):
    # Test the main output contract without creating any real artifacts
    # outside pytest tmp_path. The actual pipeline is separately tested.
    monkeypatch.setattr(bench, "_output_directory", lambda path: tmp_path / "report")
    corpus = bench._load_corpus()
    def faux_seed(base, c):
        return {"id": "synthetic"}, {"id": {"quality_status": "PENDING", "ingest_duration_ms": 1, "input_bytes": 1}}
    def faux_eval(base, c, docs, prov):
        return {
            "queries": [], "retrieval": {
                "macro_ndcg_at_3": 1.0, "macro_recall_at_3": 1.0,
                "positive_category_hit_rate": 1.0, "expected_gap_accuracy": 1.0,
            },
            "latency": {"p95_ms": 10},
            "visual_evidence": {"pack_id": "fixture-pack",
                                "attachment_category_coverage": 1.0,
                                "hash_integrity": 1.0,
                                "provenance_completeness": 1.0},
            "source_hash_integrity": 1.0, "unauthorized_quality_promotions": 0,
            "security": {"unlicensed_ingestion_rejected": True,
                         "external_chart_data_rejected": True,
                         "approved_only_excludes_pending": True},
        }
    monkeypatch.setattr(bench, "seed_corpus", faux_seed)
    monkeypatch.setattr(bench, "_run_benchmark", faux_eval)
    (tmp_path / "report").mkdir()
    _, report = bench.run()
    assert report["verdict"] == "SYNTHETIC_PILOT_PASS_NOT_PRODUCTION_QUALITY"
    assert report["verification"]["production_plannotator_gui"] == "NOT_TESTED"
    assert report["verification"]["owner_reviewed_relevance_labels"] == "NOT_TESTED"
    assert report["baseline"]["latency_gate"] == "OBSERVE_ONLY"
    assert (tmp_path / "report" / "report.md").is_file()
