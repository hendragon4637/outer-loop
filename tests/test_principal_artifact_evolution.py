"""Contract tests for opt-in artifact evolution (never publishes via dashboard)."""
import hashlib
import json
import stat
import tempfile
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_artifact_evolution as viewer


def fixture(root: Path, *, compromised: bool = False, source: str = "answer = 1\n") -> Path:
    evo = root / "evolution"
    gd = evo / "gen-005"
    files = gd / "arm-sources"
    files.mkdir(parents=True)
    base = "T01.baseline.module.py"
    cand = "T01.candidate.module.py"
    baseline = source.encode()
    candidate = b"answer = 2\n"
    (files / base).write_bytes(baseline)
    (files / cand).write_bytes(candidate)
    manifest = {
        "generation": "gen-005",
        "files": {
            base: hashlib.sha256(baseline).hexdigest(),
            cand: hashlib.sha256(candidate).hexdigest(),
        },
    }
    (gd / "ARMS.json").write_text(json.dumps(manifest))
    (gd / "results.json").write_text(json.dumps({
        "generation": "gen-005",
        "cases": [
            {"scenario_id": "T01", "arm": "baseline", "checks": {"check": True}},
            {"scenario_id": "T01", "arm": "candidate", "checks": {"check": True}},
        ],
    }))
    if compromised:
        (files / cand).write_text("changed after sealing\n")
    return evo


class ArtifactViewerTest(unittest.TestCase):
    def test_actual_baseline_and_candidate_source_and_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root, source="<script>alert(1)</script>\n")
            out = root / "viewer"
            r = viewer.render(evo, out)
            self.assertEqual((r["generations"], r["scenarios"]), (1, 1))
            self.assertIn("T01", (out / "gen-005.html").read_text())
            page = (out / "gen-005-T01.html").read_text()
            self.assertIn("Actual source diff", page)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
            self.assertNotIn("<script>", page)
            self.assertIn("answer = 2", page)
            self.assertIn("not proof", (out / "gen-005.html").read_text().lower())
            self.assertNotIn("hidden", "\n".join(p.name for p in out.iterdir()))

    def test_tamper_fails_before_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root, compromised=True)
            out = root / "viewer"
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                viewer.render(evo, out)
            self.assertFalse(out.exists())

    def test_prevents_silent_republication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root)
            out = root / "viewer"
            viewer.render(evo, out)
            with self.assertRaises(FileExistsError):
                viewer.render(evo, out)

    def test_output_must_be_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root)
            with self.assertRaises(ValueError):
                viewer.render(evo, evo / "published")
            with self.assertRaises(ValueError):
                viewer.render(evo, root)

    def test_secret_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root, source="token=ghp_" + "A" * 24 + "\n")
            with self.assertRaisesRegex(ValueError, "sensitive content"):
                viewer.render(evo, root / "viewer")

    def test_private_permissions_and_benign_path_literals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root, source='examples = ["/tmp/report", r"C:\\\\fixture"]\n')
            out = root / "viewer"
            viewer.render(evo, out)
            page = out / "gen-005-T01.html"
            self.assertIn("/tmp/report", page.read_text())
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(page.stat().st_mode), 0o600)

    def test_non_allowlisted_worker_files_are_not_included(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root)
            gd = evo / "gen-005"
            (gd / "frozen" / "hidden").mkdir(parents=True)
            (gd / "frozen" / "hidden" / "secret.py").write_text("secret")
            (gd / "arm-sources" / "T01.candidate.unsealed.py").write_text("unsealed")
            out = root / "viewer"
            viewer.render(evo, out)
            page = (out / "gen-005-T01.html").read_text()
            self.assertNotIn("secret", page)
            self.assertNotIn("unsealed", page)

    def test_symlink_worker_artifact_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = fixture(root)
            p = evo / "gen-005" / "arm-sources" / "T01.baseline.module.py"
            p.unlink()
            p.symlink_to(root / "other.py")
            with self.assertRaises(ValueError):
                viewer.collect(evo)

    def test_real_historical_generations_if_present(self):
        evo = Path(__file__).resolve().parents[1] / "outer_loop/intelligence/seed/principal-profiles/evolution"
        if not (evo / "gen-005" / "arm-sources").exists():
            self.skipTest("historical generation files absent")
        gens = viewer.collect(evo)
        ids = [g["id"] for g in gens]
        self.assertIn("gen-001", ids)
        self.assertIn("gen-005", ids)
        g5 = next(g for g in gens if g["id"] == "gen-005")
        self.assertEqual(g5["quality"], "disputed")
        self.assertIn("D01", g5["cases"])
        self.assertIn("tickets.py", g5["cases"]["D01"]["baseline"])
        self.assertIn("tickets.py", g5["cases"]["D01"]["candidate"])


if __name__ == "__main__":
    unittest.main()
