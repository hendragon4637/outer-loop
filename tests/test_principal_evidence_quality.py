"""Evidence-quality overlay regression tests; no historical results are rewritten."""
import json
import tempfile
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_evidence_quality as eq
from outer_loop.intelligence import principal_evolution as pe

EVO = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "evolution"


class QualityTests(unittest.TestCase):
    def test_gen005_defect_disqualifies_improvement_not_recorded_verdict(self):
        quality = eq.effective(EVO, "gen-005")
        self.assertEqual(quality["status"], "disputed")
        self.assertFalse(quality["eligible_for_confirmation"])
        self.assertIn("clock-rewind-oracle-defect", quality["blockers"][0])
        decision = json.loads((EVO / "gen-005" / "decision.json").read_text())
        self.assertEqual(decision["signals"]["verdict"], "provisional")
        self.assertEqual(decision["signals"]["delta"], 0.0333)
        self.assertEqual(decision["decision"]["action"], "stop_budget")

    def test_unassessed_history_is_legacy_eligible_but_not_validated(self):
        quality = eq.effective(EVO, "gen-003")
        self.assertEqual(quality["status"], "unassessed")
        self.assertTrue(quality["eligible_for_confirmation"])

    def test_corrupt_assessment_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gen = root / "gen-123"
            gen.mkdir()
            (gen / "results.json").write_text(json.dumps({"frozen_sha256": "a" * 64, "cases": []}))
            d = eq.assessment_directory(root, "gen-123")
            d.mkdir(parents=True)
            (d / "bad.json").write_text('{"wrong": true}')
            got = eq.effective(root, "gen-123")
            self.assertEqual(got["status"], "unverifiable")
            self.assertFalse(got["eligible_for_confirmation"])

    def test_append_only_validation_and_bound_frozen_hash(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gen = root / "gen-123"
            gen.mkdir()
            (gen / "results.json").write_text(json.dumps({"frozen_sha256": "a" * 64,
                "cases": [{"scenario_id": "D-test", "checks": {"G_test": True}}]}))
            assessment = {"schema_version": "1", "id": "test-defect", "generation": "gen-123",
                "effect": "exclude_improvement", "reason": "The oracle incorrectly asserts an unsupported behavior.",
                "recorded_by": "test", "source_refs": ["example"], "frozen_sha256": "a" * 64,
                "affected_checks": [{"scenario_id": "D-test", "check_group": "G_test"}]}
            path = eq.append(root, assessment)
            self.assertTrue(path.is_file())
            with self.assertRaises(FileExistsError):
                eq.append(root, assessment)
            self.assertFalse(eq.effective(root, "gen-123")["eligible_for_confirmation"])
            assessment["frozen_sha256"] = "b" * 64
            with self.assertRaises(ValueError):
                eq.validate(assessment, generation="gen-123",
                            result=json.loads((gen / "results.json").read_text()))

    def test_traversal_rejected(self):
        with self.assertRaises(ValueError):
            eq.assessment_directory(EVO, "../gen-005")
        with self.assertRaises(ValueError):
            eq.assessment_directory(EVO, "gen-005/../../")

    def test_ids_that_cannot_name_a_directory_have_no_overlay_but_append_stays_strict(self):
        for gid in ("gen-x", "", "gen-5", "../gen-005"):
            r = eq.effective(EVO, gid)
            self.assertEqual((r["status"], r["eligible_for_confirmation"], r["blockers"]), ("unassessed", True, []), gid)
        with self.assertRaises(ValueError):
            eq.assessment_directory(EVO, "gen-x")


if __name__ == "__main__":
    unittest.main()
