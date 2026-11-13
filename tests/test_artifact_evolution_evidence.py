import hashlib
import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from outer_loop.intelligence import artifact_evolution_evidence as aee


PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"


def project(root: Path, *, rel="evidence-report/screenshots/app-intake-1280.png", content=PNG) -> Path:
    (root / "evidence-report/screenshots").mkdir(parents=True)
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    row = {"path": rel, "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content), "exit_code": None}
    (root / "evidence-report/manifest.json").write_text(json.dumps({"entries": [row]}))
    return root


def experiment(root: Path, **changes) -> Path:
    data = {"experiment_id": "PDP-EXP-002", "baseline": 0.947, "candidate": 0.987,
            "threshold": 0.15, "decision": "REJECTED", "title": "PDP reuse"}
    data.update(changes)
    path = root / "experiment.json"
    path.write_text(json.dumps(data))
    return path


class EvidenceBundleTest(unittest.TestCase):
    def test_research_import_includes_read_only_fies_and_decision_lineage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gd = root / "gen-007"
            gd.mkdir()
            (gd / "fies.json").write_text(json.dumps({"experiment_id": "exp-7", "fies_status": "evaluated"}))
            (gd / "decision.json").write_text(json.dumps({
                "decision": {"action": "escalate_difficulty"},
                "signals": {"verdict": "inconclusive", "independent": False},
            }))
            collected = [{"id": "gen-007", "cases": {"S01": {"baseline": {"a": "x"}, "candidate": {"a": "y"}}},
                          "quality": "provisional", "verdict": "inconclusive", "note": "historical"}]
            with mock.patch.object(aee.sealed, "collect", return_value=collected):
                case, _ = aee.import_research(root)
            self.assertEqual(case["fies_records"][0]["experiment_id"], "exp-7")
            self.assertEqual(case["promotion_decisions"][0]["action"], "escalate_difficulty")
            self.assertFalse(case["promotion_decisions"][0]["independent"])
            self.assertEqual(len(case["fies_records"][0]["record_sha256"]), 64)

            (gd / "fies.json").unlink()
            external = root / "external.json"
            external.write_text("{}")
            (gd / "fies.json").symlink_to(external)
            with mock.patch.object(aee.sealed, "collect", return_value=collected):
                with self.assertRaisesRegex(ValueError, "unsafe JSON"):
                    aee.import_research(root)

    def test_real_single_snapshot_and_negative_experiment_are_truthful_and_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = project(root / "project")
            e = experiment(root)
            with mock.patch.object(aee, "_git_head", return_value="a" * 40):
                result = aee.render([f"project={p}", f"experiment={e}"], root / "out")
            self.assertEqual(result["cases"], 2)
            model = json.loads((root / "out/evidence.json").read_text())
            self.assertEqual(model["cases"][0]["comparison"], None)
            self.assertIn("NO_BASELINE_SCREENSHOT", model["cases"][0]["gaps"])
            self.assertEqual(model["cases"][1]["delta"], 0.04)
            self.assertEqual(model["cases"][1]["outcome"], "REJECTED")
            self.assertEqual(stat.S_IMODE((root / "out").stat().st_mode), 0o700)
            for path in (root / "out").iterdir():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_viewer_escapes_untrusted_text_and_has_offline_csp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            e = experiment(root, title="<script>alert(1)</script>")
            aee.render([f"experiment={e}"], root / "out")
            page = (root / "out/index.html").read_text()
            self.assertNotIn("<script>", page)
            self.assertIn("&lt;script&gt;", page)
            self.assertIn("default-src 'none'", page)
            self.assertNotIn("http://", page)
            self.assertNotIn("https://", page)

    def test_digest_tamper_malformed_input_and_inconsistent_decision_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = project(root / "project")
            (p / "evidence-report/screenshots/app-intake-1280.png").write_bytes(PNG + b"tamper")
            with self.assertRaisesRegex(ValueError, "digest"):
                aee.render([f"project={p}"], root / "out1")
            self.assertFalse((root / "out1").exists())
            bad = root / "bad.json"
            bad.write_text("{")
            with self.assertRaisesRegex(ValueError, "malformed"):
                aee.import_experiment(bad)
            e = experiment(root, decision="ACCEPTED")
            with self.assertRaisesRegex(ValueError, "inconsistent"):
                aee.import_experiment(e)

    def test_manifest_traversal_and_symlink_escape_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = project(root / "project")
            manifest = p / "evidence-report/manifest.json"
            data = json.loads(manifest.read_text())
            data["entries"][0]["path"] = "../outside.png"
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "traversal"):
                aee.import_project(p)
            p2 = project(root / "project2")
            shot = p2 / "evidence-report/screenshots/app-intake-1280.png"
            shot.unlink()
            external = root / "external.png"
            external.write_bytes(PNG)
            shot.symlink_to(external)
            with self.assertRaisesRegex(ValueError, "symlink"):
                aee.import_project(p2)
            source_link = root / "linked-project"
            source_link.symlink_to(p2, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "source root"):
                aee.import_project(source_link)
            e = experiment(root)
            experiment_link = root / "linked-experiment.json"
            experiment_link.symlink_to(e)
            with self.assertRaisesRegex(ValueError, "source"):
                aee.import_experiment(experiment_link)

    def test_existing_output_and_unknown_source_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            e = experiment(root)
            (root / "out").mkdir()
            with self.assertRaises(FileExistsError):
                aee.render([f"experiment={e}"], root / "out")
            with self.assertRaisesRegex(ValueError, "unsupported"):
                aee.collect([f"other={e}"])
            parent_link = root / "linked-parent"
            real_parent = root / "real-parent"
            real_parent.mkdir()
            parent_link.symlink_to(real_parent, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "output parent"):
                aee.render([f"experiment={e}"], parent_link / "bundle")

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            e = experiment(root)
            self.assertEqual(aee.main(["--source", f"experiment={e}", "--dry-run"]), 0)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ["experiment.json"])


if __name__ == "__main__":
    unittest.main()
