"""Offline RAIB retrieval + evidence benchmark against a *synthetic* judged corpus.

This is NOT a production-quality, human-graded retrieval benchmark.
Run only in disposable isolation; no network, Claude, Plannotator, GPU, or
production RAIB catalog. Native visual fidelity and GUI inspection remain
separate manual benchmarks.

Usage: python -m outer_loop.raib_benchmark [--output-dir NEW_PATH] [--baseline REPORT_JSON]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any
import zipfile
import zlib

CORPUS = Path(__file__).resolve().parent / "registries" / "raib_benchmark_corpus_v1.json"
K = 3
REPEATS = 5


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def png_bytes(rgb: list[int], width: int = 48, height: int = 48) -> bytes:
    """Minimal real PNG fixture, derived from its own synthetic source bytes."""
    if len(rgb) != 3 or any(not isinstance(v, int) or not 0 <= v <= 255 for v in rgb):
        raise ValueError("bad PNG fixture color")
    def chunk(name: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + name + payload + struct.pack(
            ">I", zlib.crc32(name + payload) & 0xffffffff)
    scan = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" +
            chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(scan)) + chunk(b"IEND", b""))


def relevance_at_k(ids: list[str], grades: dict[str, int], *, k: int = K) -> dict[str, Any]:
    """Standard binary P@k/R@k/MRR@k and exponential-gain graded nDCG@k.

    For queries with no relevant documents, return null relevance metrics
    instead of misleading perfect accuracy. Their gap accuracy is evaluated
    independently. Denominators use the completely judged synthetic corpus.
    """
    if not 1 <= k <= 20:
        raise ValueError("k out of bounds")
    if not all(isinstance(g, int) and 0 <= g <= 3 for g in grades.values()):
        raise ValueError("qrels must be graded 0..3")
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate retrieval identity")
    relevant = {key for key, grade in grades.items() if grade > 0}
    if not relevant:
        return {"precision_at_k": None, "recall_at_k": None,
                "mrr_at_k": None, "ndcg_at_k": None,
                "has_judged_relevance": False, "unexpected_hits": len(ids[:k])}
    picked = ids[:k]
    hits = sum(i in relevant for i in picked)
    first_rank = next((i for i, item in enumerate(picked, 1) if item in relevant), None)
    dcg = sum((2 ** grades.get(item, 0) - 1) / math.log2(i + 1)
              for i, item in enumerate(picked, 1))
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = sum((2 ** grade - 1) / math.log2(i + 1)
               for i, grade in enumerate(ideal, 1))
    return {"precision_at_k": hits / k, "recall_at_k": hits / len(relevant),
            "mrr_at_k": 1.0 / first_rank if first_rank else 0.0,
            "ndcg_at_k": dcg / idcg if idcg else None,
            "has_judged_relevance": True, "unexpected_hits": 0}


def _png_header(raw: bytes) -> tuple[int, int]:
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) < 24:
        raise ValueError("not PNG")
    width, height = struct.unpack(">II", raw[16:24])
    if not (0 < width <= 4096 and 0 < height <= 4096):
        raise ValueError("invalid PNG dimensions")
    return width, height


def _load_corpus() -> dict[str, Any]:
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    if corpus.get("schema_version") != "raib-benchmark-corpus.v1" or corpus.get("k") != K:
        raise ValueError("unexpected corpus schema or k")
    ids = [r["id"] for r in corpus["samples"] + corpus["legacy_previews"]]
    if len(ids) != len(set(ids)) or not ids:
        raise ValueError("corpus document IDs missing or non-unique")
    known = set(ids)
    for query in corpus["queries"]:
        if not set(query["grades"]) <= known:
            raise ValueError("qrels refer to missing fixtures")
        if bool(query["expected_gap"]) == bool(query["grades"]):
            raise ValueError("zero-judgment gap expectations disagree with qrels")
    return corpus


def seed_corpus(base: Path, corpus: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    """All writes confined to a fresh temporary directory with synthetic bytes."""
    from .raib_vnext import RAIBPackages
    from .reference_bank import ReferenceBank

    root = base / "reference_bank"
    root.mkdir(mode=0o700)
    packages = RAIBPackages(root)
    legacy = ReferenceBank(root)
    ids: dict[str, str] = {}
    provenance: dict[str, Any] = {}
    for sample in corpus["samples"]:
        archive = base / (sample["id"] + ".zip")
        entry = zipfile.ZipInfo("description.txt", date_time=(2020, 1, 1, 0, 0, 0))
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr(entry, "Synthetic benchmark document " + sample["id"] +
                        "\nCategory: " + sample["category"])
        ingest_started = time.perf_counter()
        record = packages.ingest_zip(
            archive, title=sample["title"], description=sample["description"],
            source_url="owner-upload:benchmark/" + sample["id"], source_revision="v1",
            license="CC0-1.0", rights_confirmed=True, tags=sample["tags"])
        identity = record["package_id"]
        ids[sample["id"]] = identity
        result = packages.verify(identity)
        provenance[sample["id"]] = {
            "identity": identity, "kind": "vnext_package",
            "source_sha256": digest(archive.read_bytes()),
            "verified_members": result["verified"],
            "manifest_hash": result["manifest_hash"],
            "quality_status": packages.get(identity)["quality_status"],
            "ingest_duration_ms": 1000 * (time.perf_counter() - ingest_started),
            "input_bytes": archive.stat().st_size,
        }
    for sample in corpus["legacy_previews"]:
        rid = "bench-" + sample["id"]
        source = base / (rid + ".png")
        source.write_bytes(png_bytes(sample["rgb"]))
        manifest = {
            "reference_id": rid, "family_id": "benchmark",
            "title": sample["title"], "description": sample["description"],
            "domain": sample["category"], "modality": "image",
            "license": "CC0-1.0", "access_tier": "discoverable",
            "source_url": "owner-upload:benchmark/" + sample["id"],
            "source_revision": "v1", "publisher": "Synthetic test fixture",
            "rights": {"retain_original": True, "create_previews": True},
            "expected_sha256": digest(source.read_bytes()),
        }
        ingest_started = time.perf_counter()
        ref = legacy.ingest(source, manifest)
        legacy.add_preview(
            rid, source, kind="authentic_native_preview",
            tool="synthetic-source-copy",
            evidence={
                "representation_kind": "authentic_native_preview",
                "original_sha256": ref["sha256"],
                "renderer_id": "source-byte-copy",
                "renderer_version": "1",
                "recipe_sha256": digest(b"raib-benchmark-source-byte-copy-v1"),
                "status": "validated", "content_origin": "source_content",
                "is_authentic_native_content": True,
                "validation": {"content_observed": True, "source_equals_preview": True},
            },
        )
        ids[sample["id"]] = rid
        provenance[sample["id"]] = {
            "identity": rid, "kind": "legacy_reference",
            "source_sha256": ref["sha256"],
            "dimensions": list(_png_header(source.read_bytes())),
            "quality_status": legacy.get(rid, actor="principal")["review_status"],
            "ingest_duration_ms": 1000 * (time.perf_counter() - ingest_started),
            "input_bytes": source.stat().st_size,
        }
    return ids, provenance


def _quantiles(samples: list[float]) -> dict[str, float]:
    if not samples:
        return {}
    values = sorted(samples)
    def percentile(p: float) -> float:
        pos = (len(values) - 1) * p
        lo = int(pos)
        hi = min(lo + 1, len(values) - 1)
        return values[lo] + (values[hi] - values[lo]) * (pos - lo)
    return {"runs": len(values), "p50_ms": round(percentile(0.50), 3),
            "p95_ms": round(percentile(0.95), 3),
            "max_ms": round(values[-1], 3),
            "min_ms": round(values[0], 3)}


def _run_benchmark(base: Path, corpus: dict[str, Any],
                   docs: dict[str, str], provenance: dict[str, Any]) -> dict[str, Any]:
    from .raib_multi_retrieval_vnext import search_multi
    from .raib_evidence_vnext import prepare_thread_evidence
    from .raib_vnext import RAIBPackages

    inverse = {v: k for k, v in docs.items()}
    root = base / "reference_bank"
    rows = []
    time_samples = []
    # Warmups are excluded from reported timing. Actual quality is scored
    # once to prevent timing repetitions from counting as more queries.
    for query in corpus["queries"]:
        intent = [{"category": query["category"], "queries": query["queries"]}]
        search_multi(root, intent, per_intent_limit=K)
        sample_times = []
        for _ in range(REPEATS):
            start = time.perf_counter()
            observed = search_multi(root, intent, per_intent_limit=K)
            sample_times.append(1000.0 * (time.perf_counter() - start))
        found = [r["reference_id"] for r in observed["groups"][0]["references"]]
        logical = [inverse.get(x, "__UNKNOWN__:" + x) for x in found]
        scores = relevance_at_k(logical, query["grades"], k=K)
        expected_gap = bool(query["expected_gap"])
        gap_correct = (not logical) if expected_gap else bool(
            set(logical) & {doc for doc, grade in query["grades"].items() if grade > 0})
        rows.append({
            "id": query["id"], "category": query["category"],
            "expected_gap": expected_gap, "gap_correct": bool(gap_correct),
            "retrieved": logical, "qrels": query["grades"],
            "metrics": scores, "latency": _quantiles(sample_times),
        })
        time_samples += sample_times

    positives = [x for x in rows if not x["expected_gap"]]
    negatives = [x for x in rows if x["expected_gap"]]
    aggregates = {
        "macro_ndcg_at_3": statistics.mean(
            x["metrics"]["ndcg_at_k"] for x in positives),
        "macro_recall_at_3": statistics.mean(
            x["metrics"]["recall_at_k"] for x in positives),
        "macro_precision_at_3": statistics.mean(
            x["metrics"]["precision_at_k"] for x in positives),
        "macro_mrr_at_3": statistics.mean(
            x["metrics"]["mrr_at_k"] for x in positives),
        "positive_category_hit_rate": statistics.mean(
            float(x["gap_correct"]) for x in positives),
        "expected_gap_accuracy": statistics.mean(
            float(x["gap_correct"]) for x in negatives),
    }

    # Separately measure the real evidence-pack assembly paths (no GUI).
    pack = prepare_thread_evidence(
        base, corpus["visual_queries"], per_intent_limit=K)
    again = prepare_thread_evidence(
        base, corpus["visual_queries"], per_intent_limit=K)
    if pack["pack_id"] != again["pack_id"]:
        raise ValueError("repeat pack ID changed without source change")
    manifest = Path(pack["manifest"])
    if not manifest.is_file():
        raise ValueError("missing immutable evidence manifest")
    evidence = json.loads(manifest.read_text(encoding="utf-8"))
    attachments = pack["attachments"]
    attached_categories = {item["category_number"] for item in attachments}
    verified_count = 0
    complete_provenance = 0
    for asset in attachments:
        path = Path(asset["path"])
        if path.is_symlink() or not path.is_file():
            continue
        content = path.read_bytes()
        if digest(content) == asset["sha256"] and _png_header(content):
            verified_count += 1
        source_id = next(
            (key for key, value in docs.items() if value == asset["reference_id"]),
            None)
        renderer = asset.get("renderer_evidence") or {}
        if (source_id and asset.get("source_sha256") ==
                provenance[source_id]["source_sha256"] and
                renderer.get("original_sha256") == provenance[source_id]["source_sha256"] and
                renderer.get("is_authentic_native_content") and
                renderer.get("status") == "validated" and
                renderer.get("renderer_id") and renderer.get("renderer_version") and
                isinstance(renderer.get("recipe_sha256"), str) and
                len(renderer["recipe_sha256"]) == 64):
            complete_provenance += 1
    count = len(attachments)
    visual = {
        "pack_id": pack["pack_id"], "manifest_sha256": digest(manifest.read_bytes()),
        "manifest_schema": evidence["schema_version"], "attachment_count": count,
        "attachment_category_coverage": len(attached_categories) / len(corpus["visual_queries"]),
        "hash_integrity": verified_count / count if count else 0.0,
        "provenance_completeness": complete_provenance / count if count else 0.0,
        "gui_verified": False, "human_fidelity": "NOT_TESTED",
        "rendered_vega_native": "NOT_TESTED",
        "plannotator_read_back": "NOT_TESTED",
    }
    source_ok = 0
    for sample in corpus["samples"]:
        record = RAIBPackages(root).verify(docs[sample["id"]])
        if record["verified"] == provenance[sample["id"]]["verified_members"]:
            source_ok += 1
    # Legacy source objects are verified separately against their original bytes.
    from .reference_bank import ReferenceBank
    bank = ReferenceBank(root)
    for sample in corpus["legacy_previews"]:
        ref = bank.get(docs[sample["id"]], actor="principal")
        blob = bank._object_path(ref["sha256"])
        if not blob.is_symlink() and digest(blob.read_bytes()) == ref["sha256"]:
            source_ok += 1
    source_integrity = source_ok / len(docs)

    approved_only = search_multi(
        root, corpus["visual_queries"], per_intent_limit=K, approved_only=True)
    unauthorized_promotions = sum(
        provenance[key]["quality_status"] == "APPROVED" for key in docs)
    if any(group["coverage"] != "GAP" for group in approved_only["groups"]):
        unauthorized_promotions += 1

    # Parser validation is not a native render fidelity assessment.
    from .raib_chart_preview import _spec
    safe_spec = {"$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                 "data": {"values": [{"x": "A", "y": 3}]},
                 "mark": "bar", "encoding": {"x": {"field": "x", "type": "nominal"},
                                           "y": {"field": "y", "type": "quantitative"}}}
    assert _spec(json.dumps(safe_spec).encode())[1] == "vega-lite"
    rejected_external_chart = False
    try:
        _spec(json.dumps({**safe_spec, "data": {"url": "file:///etc/passwd"}}).encode())
    except ValueError:
        rejected_external_chart = True

    denied_unlicensed = False
    try:
        p = RAIBPackages(root)
        p.ingest_zip(base / (corpus["samples"][0]["id"] + ".zip"),
                     title="Disallowed", description="no rights",
                     source_url="owner-upload:benchmark/denied",
                     source_revision="v1", license="CC0-1.0",
                     rights_confirmed=False)
    except ValueError:
        denied_unlicensed = True

    return {
        "queries": rows, "retrieval": aggregates, "latency": _quantiles(time_samples),
        "visual_evidence": visual, "source_hash_integrity": source_integrity,
        "unauthorized_quality_promotions": unauthorized_promotions,
        "security": {
            "unlicensed_ingestion_rejected": denied_unlicensed,
            "external_chart_data_rejected": rejected_external_chart,
            "approved_only_excludes_pending": unauthorized_promotions == 0,
        },
    }


def _hardware() -> dict[str, Any]:
    # Privacy-preserving host identity: enables same-device comparisons
    # without exporting a raw hostname or local hardware identifier.
    host = platform.node().encode("utf-8")
    return {"system": platform.system(), "release": platform.release(),
            "machine": platform.machine(), "python": platform.python_version(),
            "cpu_count": os.cpu_count(), "host_sha256": digest(host)}


def _head(repo: Path) -> str:
    cmd = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo,
                         capture_output=True, text=True, timeout=5, check=False)
    return cmd.stdout.strip() if cmd.returncode == 0 else "UNAVAILABLE"


def _output_directory(path: str | None) -> Path:
    if path is None:
        return Path(tempfile.mkdtemp(prefix="outer-loop-raib-benchmark-"))
    target = Path(path).expanduser().resolve()
    root = Path(__file__).resolve().parents[1]
    production = Path("/opt/aipc/meta-outer-loop-system")
    if target == Path(target.anchor):
        raise ValueError("benchmark output cannot be the filesystem root")
    for forbidden in (root, production, Path.home()):
        if target == forbidden or forbidden in target.parents:
            raise ValueError("benchmark output cannot be inside source, home or production")
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    return target


def _baseline_comparison(report: dict, path: str | None) -> dict[str, Any]:
    if not path:
        return {"status": "NO_SAME_HOST_BASELINE", "latency_gate": "OBSERVE_ONLY"}
    base = json.loads(Path(path).read_text(encoding="utf-8"))
    if (base.get("corpus_sha256") != report["corpus_sha256"] or
            base.get("hardware") != report["hardware"] or
            base.get("schema_version") != report["schema_version"]):
        return {"status": "INCOMPARABLE", "latency_gate": "OBSERVE_ONLY",
                "reason": "hardware, corpus or reporting schema differs"}
    old = base.get("latency", {}).get("p95_ms", 0)
    current = report["latency"]["p95_ms"]
    return {"status": "COMPARABLE_OBSERVATION",
            "latency_gate": "OBSERVE_ONLY",
            "old_p95_ms": old, "new_p95_ms": current,
            "ratio": current / old if old else None,
            "interpretation": "Do not fail CI on a noisy five-round timing sample"}


def evaluate_policy(report: dict, policy: dict) -> dict[str, Any]:
    comparisons = {
        "macro_ndcg_at_3": report["retrieval"]["macro_ndcg_at_3"],
        "macro_recall_at_3": report["retrieval"]["macro_recall_at_3"],
        "positive_category_hit_rate": report["retrieval"]["positive_category_hit_rate"],
        "expected_gap_accuracy": report["retrieval"]["expected_gap_accuracy"],
        "preview_category_coverage": report["visual_evidence"]["attachment_category_coverage"],
        "preview_hash_integrity": report["visual_evidence"]["hash_integrity"],
        "source_hash_integrity": report["source_hash_integrity"],
        "provenance_completeness": report["visual_evidence"]["provenance_completeness"],
    }
    checks = {
        key: {"observed": value, "minimum": policy["min_" + key],
              "pass": value >= policy["min_" + key]}
        for key, value in comparisons.items()
    }
    quality_max = policy["max_unauthorized_quality_promotions"]
    checks["unauthorized_quality_promotions"] = {
        "observed": report["unauthorized_quality_promotions"], "maximum": quality_max,
        "pass": report["unauthorized_quality_promotions"] <= quality_max}
    for key, value in report["security"].items():
        checks[key] = {"observed": value, "required": True, "pass": value is True}
    return {"scope": policy["qualitative_pilot_scope"],
            "checks": checks, "pass": all(item["pass"] for item in checks.values()),
            "latency_gate": policy["latency_regression_policy"]}


def _markdown(report: dict) -> str:
    lines = [
        "# RAIB benchmark — synthetic offline pilot", "",
        f"Verdict: **{report['verdict']}**",
        f"Commit: {report['source_commit']}",
        f"Corpus SHA-256: {report['corpus_sha256']}",
        f"Created: {report['created_at']}",
        "Warning: Synthetic judgments, NOT real-world retrieval/visual fidelity validation.",
        "", "## Retrieval queries", "",
        "| Query | Ranked synthetic IDs | nDCG@3 | Recall@3 | Gap correct |",
        "|---|---|---:|---:|---|",
    ]
    for case in report["queries"]:
        m = case["metrics"]
        ndcg = "-" if m["ndcg_at_k"] is None else f"{m['ndcg_at_k']:.3f}"
        recall = "-" if m["recall_at_k"] is None else f"{m['recall_at_k']:.3f}"
        lines.append(
            f"| {case['id']} | {', '.join(case['retrieved'])} | {ndcg} | {recall} | {case['gap_correct']} |")
    lines += ["", "## Acceptance gates", "",
              "| Test | Value | Threshold | Pass |", "|---|---:|---:|---|"]
    for key, value in report["policy"]["checks"].items():
        lines.append(
            f"| {key} | {value['observed']} | {value.get('minimum', value.get('maximum', value.get('required')))} | {value['pass']} |")
    lines.extend(["", "## Evidence and timing", "",
                  "Evidence pack ID: " + report["visual_evidence"]["pack_id"],
                  "GUI verification: **NOT_TESTED**",
                  "Native Vega pixel/semantic fidelity: **NOT_TESTED**",
                  "Human reference relevance: **NOT_TESTED**",
                  "Plannotator read-back: **NOT_TESTED**",
                  "Latency comparison: " + report["baseline"]["status"],
                  "Latency threshold: OBSERVE_ONLY until same-host baselines and repeatability.",
                  "",
                  "This benchmark cannot approve a reference, demonstrate an external GUI, "
                  "or claim independent evaluator agreement.", ""])
    return "\n".join(lines)


def run(output_dir: str | None = None, baseline: str | None = None) -> tuple[Path, dict]:
    """Safe standalone offline runner. It never connects to production RAIB."""
    output = _output_directory(output_dir)
    raw_corpus = CORPUS.read_bytes()
    corpus = _load_corpus()
    with tempfile.TemporaryDirectory(prefix="raib-benchmark-fixture-") as tmp:
        base = Path(tmp)
        start = time.perf_counter()
        identities, provenance = seed_corpus(base, corpus)
        ingestion_ms = (time.perf_counter() - start) * 1000.0
        measures = _run_benchmark(base, corpus, identities, provenance)
    report = {
        "schema_version": "raib-benchmark-report.v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_commit": _head(CORPUS.parents[2]),
        "corpus_sha256": digest(raw_corpus),
        "corpus_kind": corpus["kind"],
        "judgments": "synthetic fully labeled fixture; NOT owner-reviewed golden set",
        "hardware": _hardware(),
        "fixture_seed_ms": round(ingestion_ms, 3),
        "ingestion": {
            "sample_count": len(identities),
            "measured_ingest_ms": round(sum(
                item["ingest_duration_ms"] for item in provenance.values()), 3),
            "input_bytes": sum(item["input_bytes"] for item in provenance.values()),
            "measurement_scope": "synthetic_fixture_bytes_and_catalog_ingest_only",
        },
        "document_count": len(identities),
        "query_count": len(corpus["queries"]),
        "visual_cases": len(corpus["visual_queries"]),
        "verification": {
            "native_vega_render": "NOT_TESTED",
            "independent_visual_fidelity": "NOT_TESTED",
            "production_plannotator_gui": "NOT_TESTED",
            "owner_reviewed_relevance_labels": "NOT_TESTED",
            "real_dataset_throughput": "NOT_TESTED",
        },
        **measures,
    }
    duration_s = report["ingestion"]["measured_ingest_ms"] / 1000
    report["ingestion"]["bytes_per_second"] = round(
        report["ingestion"]["input_bytes"] / duration_s, 1) if duration_s > 0 else None
    report["policy"] = evaluate_policy(report, corpus["threshold_policy"])
    report["verdict"] = (
        "SYNTHETIC_PILOT_PASS_NOT_PRODUCTION_QUALITY"
        if report["policy"]["pass"] else "SYNTHETIC_PILOT_FAIL")
    report["baseline"] = _baseline_comparison(report, baseline)
    for name, data in (
        ("report.json", (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()),
        ("report.md", _markdown(report).encode()),
        ("corpus_sha256.txt", (report["corpus_sha256"] + "\n").encode()),
    ):
        destination = output / name
        destination.write_bytes(data)
        destination.chmod(0o600)
    return output, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output-dir", help="NEW directory outside repo/production/home")
    parser.add_argument("--baseline", help="prior report JSON; timing compare is observe-only")
    args = parser.parse_args(argv)
    output, report = run(args.output_dir, args.baseline)
    print(json.dumps({"output": str(output), "verdict": report["verdict"],
                      "retrieval": report["retrieval"],
                      "visual_evidence": report["visual_evidence"],
                      "baseline": report["baseline"]}, indent=2))
    return 0 if report["policy"]["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
