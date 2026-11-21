"""Focused regression tests for the non-executing vNext coordination additions."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

from outer_loop.principal_contract_vnext import principal_contract, summarize_stage
from outer_loop.raib_multi_retrieval_vnext import (
    expand_queries, render_reference_pack, search_multi,
)
from outer_loop.executor_lifecycle_vnext import handoff
from outer_loop.raib_evidence_vnext import extract_package


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, *_):
        return []


class FakePackages:
    def search(self, query, limit, approved_only=False):
        if query == "dashboard":
            return [{"package_id": "pkg-dash", "title": "Analytics sample",
                     "license": "CC0", "quality_status": "PENDING",
                     "manifest_hash": "abc"}] if not approved_only else []
        return []

    def search_legacy(self, query, limit, approved_only=False):
        return []

    def get(self, package_id):
        return {"source_url": "https://example.org/analytics",
                "source_revision": "rev1",
                "original_archive_sha256": "f" * 64,
                "members": []}

    def connect(self):
        return FakeConnection()


class FakeBank:
    def _batch_retrieval_audit(self):
        from contextlib import nullcontext

        return nullcontext()

    def search(self, query, actor, max_results):
        if query == "layout":
            return [{"reference_id": "ui-001", "title": "UI composition",
                     "license": "CC0", "review_status": "APPROVED", "sha256": "a" * 64}]
        return []

    def get(self, ref_id, actor):
        return {"representations": [
                    {"representation_id": "repr-01", "kind": "authentic_preview",
                     "sha256": "b" * 64, "mime_type": "image/png"}],
                "source_url": "https://example.org/ui",
                "source_revision": "main"}


class PrincipalContractTests(unittest.TestCase):
    def test_contract_routes_to_factory_not_shell(self):
        doc = principal_contract()
        self.assertIn("MCP first", doc["priority"])
        routes = sum([s["tools"] for s in doc["stages"]], [])
        self.assertIn("run_start", routes)
        self.assertIn("executor_vnext_lifecycle_handoff", routes)
        self.assertIn("reference_evidence_vnext_publish", routes)

    def test_run_phase_never_claims_auto_completion(self):
        state = summarize_stage({"phase": "awaiting_harness"}, {"queue_state": "done"})
        self.assertFalse(state["ready_to_delegate"])
        self.assertIn("test gate receipt", state["blockers"][0])
        self.assertIn("lifecycle_handoff", state["next"])


class MultiRetrievalTests(unittest.TestCase):
    def test_multi_category_search_preserves_both_coverage_groups(self):
        with mock.patch("outer_loop.raib_vnext.RAIBPackages", return_value=FakePackages()):
            with mock.patch("outer_loop.reference_bank.ReferenceBank", return_value=FakeBank()):
                data = search_multi("/unused", [
                    {"category": "UI UX", "queries": ["layout"]},
                    {"category": "analytics", "queries": ["dashboard"]},
                    {"category": "unknown-topic-zzx", "queries": ["zzxnothing"]},
                ])
        self.assertEqual([g["coverage"] for g in data["groups"]], ["FOUND", "FOUND", "GAP"])
        self.assertEqual(data["groups"][0]["references"][0]["reference_id"], "ui-001")
        self.assertEqual(data["groups"][1]["references"][0]["review_status"], "PENDING")
        self.assertEqual(data["missing_categories"], ["unknown-topic-zzx"])
        markdown = render_reference_pack(data)
        self.assertIn("UI UX", markdown)
        self.assertIn("analytics", markdown)
        self.assertIn("Unapproved", markdown)

    def test_query_expansion_is_bounded(self):
        queries = expand_queries("UI/UX and dashboard analytics")
        self.assertIn("dashboard", queries)
        self.assertIn("analytics", queries)
        self.assertLessEqual(len(queries), 12)

    def test_invalid_categories_are_not_silently_ignored(self):
        with self.assertRaises(ValueError):
            search_multi("/unused", [])


class SourceEvidenceTests(unittest.TestCase):
    def test_real_gltf_extraction_receipt_is_content_addressed(self):
        from outer_loop.raib_vnext import RAIBPackages
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            (base / "reference_bank").mkdir()
            archive = base / "source.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("sample.gltf", json.dumps({
                    "asset": {"version": "2.0"}, "scenes": [{}],
                    "nodes": [{}, {}], "meshes": [{}], "animations": [],
                }))
            bank = RAIBPackages(base / "reference_bank")
            pkg = bank.ingest_zip(
                archive, title="test model", description="test",
                source_url="owner-upload:test-model", source_revision="1",
                license="CC0", rights_confirmed=True)
            report = extract_package(base, pkg["package_id"], persist=True)
            self.assertEqual(report["quality_verdict"], "NOT_EVALUATED")
            self.assertFalse(report["independent_review"])
            self.assertEqual(report["inspected_members"][0]["gltf_counts"]["nodes"], 2)
            self.assertTrue(Path(report["receipt_path"]).is_file())
            again = extract_package(base, pkg["package_id"], persist=True)
            self.assertEqual(again["receipt_sha256"], report["receipt_sha256"])

    def test_extraction_limits(self):
        with self.assertRaises(ValueError):
            extract_package("/nowhere", "pkg-x", max_members=200)


class HandoffGuardTests(unittest.TestCase):
    def test_default_disabled_must_not_touch_graph(self):
        with mock.patch.dict("os.environ", {"OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT": "0"}):
            with self.assertRaisesRegex(RuntimeError, "disabled"):
                handoff("/nowhere", "job-id", gate="passed",
                        expected_commit_sha="f" * 40, gate_evidence_ref="test-log",
                        approval_ref="owner-approval",
                        evidence_manifest_sha256="a" * 64)


if __name__ == "__main__":
    unittest.main()


def test_preview_availability_creates_immutable_pack_revision(tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path
    from outer_loop import raib_evidence_vnext as evidence

    result = {"groups": [{"category": "Analytics", "count": 1,
                          "references": [{"preview_candidates": [{"kind": "native-chart"}]}]}]}
    monkeypatch.setattr(evidence, "search_multi", lambda *a, **kw: result)
    monkeypatch.setattr(evidence, "render_reference_pack", lambda result: "Evidence")
    monkeypatch.setattr(evidence, "_preview_file", lambda *a: None)
    before = evidence.prepare_thread_evidence(tmp_path, [])
    original = Path(before["manifest"]).read_bytes()

    def available(base, number, item, folder):
        path = folder / "chart.png"
        data = b"synthetic image bytes"
        path.write_bytes(data)
        return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(),
                "category_number": number, "reference_id": "chart",
                "representation_kind": "native-chart"}

    monkeypatch.setattr(evidence, "_preview_file", available)
    revised = evidence.prepare_thread_evidence(tmp_path, [])
    assert revised["pack_id"] != before["pack_id"]
    assert Path(before["manifest"]).read_bytes() == original
    assert evidence.prepare_thread_evidence(tmp_path, []) == revised
