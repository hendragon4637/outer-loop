"""Score an externally frozen, adjudicated RAIB retrieval export read-only.

This evaluator does NOT authenticate reviewer identities or access the
production RAIB catalog. It rejects any top-k unjudged retrieval output and
template-like datasets. The result is a measurement, not quality approval.

Usage:
 python -m outer_loop.raib_judged_eval --input /tmp/frozen-judgments.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
from typing import Any

from .raib_benchmark import relevance_at_k


def score(dataset: dict[str, Any]) -> dict[str, Any]:
    if dataset.get("schema_version") != "raib-human-qrels.v1":
        raise ValueError("wrong dataset schema")
    if dataset.get("dataset_split") != "holdout":
        raise ValueError("only frozen holdout evaluation is supported")
    snapshot = dataset.get("catalog_snapshot_sha256")
    if not isinstance(snapshot, str) or len(snapshot) != 64:
        raise ValueError("frozen catalog hash required")
    if not all(c in "0123456789abcdef" for c in snapshot.lower()):
        raise ValueError("malformed frozen catalog SHA256")
    protocol = dataset.get("annotation_protocol") or {}
    if not all(isinstance(protocol.get(name), str) and protocol[name].strip()
               for name in ("first_annotator_ref", "second_annotator_ref",
                            "adjudication_ref")):
        raise ValueError("two labeled annotators and adjudication receipts required")
    if protocol["first_annotator_ref"] == protocol["second_annotator_ref"]:
        raise ValueError("annotation identities must be distinct labels")
    queries = dataset.get("queries")
    if not isinstance(queries, list) or not 3 <= len(queries) <= 300:
        raise ValueError("3..300 frozen judged queries required")
    k = int(dataset.get("k", 3))
    if not 1 <= k <= 20:
        raise ValueError("invalid cut-off")
    found_ids = set()
    rows = []
    for item in queries:
        ident = item["id"]
        if not isinstance(ident, str) or not ident or ident in found_ids:
            raise ValueError("missing/duplicate query ID")
        found_ids.add(ident)
        ranked = item.get("retrieved")
        qrels = item.get("qrels")
        if not isinstance(ranked, list) or not all(isinstance(x, str) for x in ranked):
            raise ValueError("retrieved ranked reference IDs required")
        if not isinstance(qrels, dict):
            raise ValueError("per-query adjudicated graded judgments required")
        unjudged = [ref for ref in ranked[:k] if ref not in qrels]
        if unjudged:
            raise ValueError("unjudged top-k retrieval: " + ",".join(unjudged)[:160])
        # A fully pooled holdout query must list relevant documents even
        # if not retrieved; otherwise recall is inflated. Data preparation
        # and candidate pooling remain an external independent responsibility.
        grades = {key: int(value) for key, value in qrels.items()}
        expected_gap = bool(item.get("expected_gap"))
        known_relevant = sum(v > 0 for v in grades.values())
        if expected_gap and known_relevant:
            raise ValueError("expected gap conflicts with qrels")
        if not expected_gap and known_relevant == 0:
            raise ValueError("non-gap query has no relevant documents")
        measures = relevance_at_k(ranked, grades, k=k)
        rows.append({
            "id": ident, "category": item.get("category"),
            "expected_gap": expected_gap, "returned_at_k": len(ranked[:k]),
            "metrics": measures,
            "correct_gap_behavior": (len(ranked) == 0 if expected_gap else
                                     any(grades.get(x, 0) > 0 for x in ranked[:k])),
            "judged_at_k": 1.0,
        })
    positives = [row for row in rows if not row["expected_gap"]]
    gaps = [row for row in rows if row["expected_gap"]]
    agg = {
        "macro_ndcg_at_k": statistics.mean(
            x["metrics"]["ndcg_at_k"] for x in positives) if positives else None,
        "macro_recall_at_k": statistics.mean(
            x["metrics"]["recall_at_k"] for x in positives) if positives else None,
        "macro_mrr_at_k": statistics.mean(
            x["metrics"]["mrr_at_k"] for x in positives) if positives else None,
        "macro_precision_at_k": statistics.mean(
            x["metrics"]["precision_at_k"] for x in positives) if positives else None,
        "positive_category_hit_rate": statistics.mean(
            float(x["correct_gap_behavior"]) for x in positives) if positives else None,
        "negative_gap_accuracy": statistics.mean(
            float(x["correct_gap_behavior"]) for x in gaps) if gaps else None,
    }
    return {
        "schema_version": "raib-human-judged-evaluation.v1",
        "dataset_id": dataset.get("dataset_id"),
        "catalog_snapshot_sha256": snapshot,
        "annotation_receipt_status": "SELF_REPORTED_NOT_AUTHENTICATED",
        "k": k, "query_count": len(rows), "rows": rows, "metrics": agg,
        "verdict": "MEASURED_HOLDOUT_REQUIRES_REVIEW",
        "approval": "NONE",
        "limitations": [
            "Candidate-pool exhaustiveness and relevance grading are not authenticated by this evaluator.",
            "Real references not judged in the top-k fail evaluation rather than defaulting to grade 0.",
            "Do not compare with synthetic corpus thresholds or promote RAIB quality automatically.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--input", required=True, help="frozen human-reviewed JSON export")
    args = parser.parse_args(argv)
    source = Path(args.input).expanduser().resolve(strict=True)
    if not source.is_file() or source.stat().st_size > 2_000_000:
        parser.error("invalid or oversized judgments JSON")
    report = score(json.loads(source.read_text(encoding="utf-8")))
    report["dataset_file_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
