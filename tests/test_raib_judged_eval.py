"""Frozen real-qrels scoring must fail closed on absent review or unjudged hits."""
import pytest
from outer_loop.raib_judged_eval import score


def fixture():
    return {
        "schema_version": "raib-human-qrels.v1",
        "dataset_id": "synthetic-unit-test",
        "catalog_snapshot_sha256": "a" * 64,
        "dataset_split": "holdout", "k": 3,
        "annotation_protocol": {
            "first_annotator_ref": "simulated-annotator-one",
            "second_annotator_ref": "simulated-annotator-two",
            "adjudication_ref": "simulated-adjudication",
        },
        "queries": [
            {"id": "ui", "category": "UI/UX", "expected_gap": False,
             "retrieved": ["ui1", "ui2"], "qrels": {"ui1": 3, "ui2": 1, "noise": 0}},
            {"id": "dashboard", "category": "Analytics", "expected_gap": False,
             "retrieved": ["dash1"], "qrels": {"dash1": 3, "dash2": 2}},
            {"id": "empty", "category": "Unknown", "expected_gap": True,
             "retrieved": [], "qrels": {"noise": 0}},
        ],
    }


def test_scores_holdout_without_granting_approval():
    result = score(fixture())
    assert result["query_count"] == 3
    assert result["metrics"]["negative_gap_accuracy"] == 1
    assert result["metrics"]["macro_recall_at_k"] < 1
    assert result["verdict"] == "MEASURED_HOLDOUT_REQUIRES_REVIEW"
    assert result["annotation_receipt_status"] == "SELF_REPORTED_NOT_AUTHENTICATED"
    assert result["approval"] == "NONE"


def test_refuses_unjudged_or_incomplete_review():
    source = fixture()
    source["queries"][0]["retrieved"].append("unjudged")
    with pytest.raises(ValueError, match="unjudged"):
        score(source)
    source = fixture()
    source["annotation_protocol"]["adjudication_ref"] = None
    with pytest.raises(ValueError, match="adjudication"):
        score(source)


def test_refuses_invalid_gap_and_reused_review_label():
    data = fixture()
    data["queries"][2]["qrels"]["relevant"] = 2
    with pytest.raises(ValueError, match="expected gap"):
        score(data)
    data = fixture()
    data["annotation_protocol"]["second_annotator_ref"] = "simulated-annotator-one"
    with pytest.raises(ValueError, match="distinct"):
        score(data)
