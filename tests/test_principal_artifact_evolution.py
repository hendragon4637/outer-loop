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


PNG = b"\x89PNG\r\n\x1a\n" + b"fakepixels"
HTML = "<!doctype html><html><head><title>t</title></head><body><script>document.title='x'</script></body></html>"


def ui_fixture(root: Path, *, tamper_shot: bool = False) -> Path:
    """A UX generation: two paired scenarios' index.html, sealed PNGs, a frozen scenario, an audit record and a recorded verdict."""
    evo = root / "evolution"
    gd = evo / "gen-009"
    (gd / "arm-sources").mkdir(parents=True)
    (gd / "ui-evidence").mkdir()
    (gd / "frozen" / "scenarios").mkdir(parents=True)
    files, shots = {}, {}
    for arm in ("baseline", "candidate"):
        raw = (HTML + "<!--" + arm + "-->").encode()
        files["S03." + arm + ".index.html"] = hashlib.sha256(raw).hexdigest()
        (gd / "arm-sources" / ("S03." + arm + ".index.html")).write_bytes(raw)
        name = "S03." + arm + "-mobile.png"
        shots[name] = hashlib.sha256(PNG).hexdigest()
        (gd / "ui-evidence" / name).write_bytes(PNG + (b"x" if tamper_shot else b""))
    (gd / "ARMS.json").write_text(json.dumps({"generation": "gen-009", "files": files}))
    (gd / "ui-evidence.json").write_text(json.dumps({"files": shots}))
    spec = b"# S-ux_product_design-03 spec <b>x</b>\n"
    (gd / "frozen" / "scenarios" / "S-ux_product_design-03.md").write_bytes(spec)
    (gd / "frozen" / "criteria.json").write_text(json.dumps({"scenarios": {"S-ux_product_design-03": {"spec_sha256": hashlib.sha256(spec).hexdigest()}}}))
    (gd / "audit.json").write_text(json.dumps({"summary": "audit <i>summary</i>", "findings": [
        {"id": "A1", "severity": "medium", "title": "t", "detail": "d", "status": "open", "case": "S03"}]}))
    (gd / "results.json").write_text(json.dumps({"generation": "gen-009", "result": {"verdict": "inconclusive", "note": "protocol-only"}, "cases": [
        {"scenario_id": "S-ux_product_design-03", "arm": "baseline", "checks": {"G1": True, "S1": False}},
        {"scenario_id": "S-ux_product_design-03", "arm": "candidate", "checks": {"G1": True, "S1": True}}]}))
    return evo


class UiEvidenceViewerTest(unittest.TestCase):
    def test_screenshots_checks_spec_audit_and_verdict_are_shown_and_private(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "viewer"
            viewer.render(ui_fixture(root), out)
            page = (out / "gen-009-S03.html").read_text()
            self.assertIn('src="shot-gen-009-S03-baseline-mobile.png"', page)
            self.assertIn("img-src &#39;self&#39;", page)
            self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)  # frozen scenario text is escaped
            self.assertIn('<td class="fail">fail</td>', page)
            self.assertNotIn("<iframe", page)  # no live preview unless asked for
            self.assertNotIn("frame-src", page)
            gen = (out / "gen-009.html").read_text()
            self.assertIn("inconclusive", gen)
            self.assertIn("audit &lt;i&gt;summary&lt;/i&gt;", gen)
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o700)
            for f in out.iterdir():
                self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600, f.name)
            self.assertEqual((out / "shot-gen-009-S03-candidate-mobile.png").read_bytes(), PNG)

    def test_tampered_screenshot_fails_before_any_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "UI evidence digest"):
                viewer.render(ui_fixture(root, tamper_shot=True), root / "viewer")
            self.assertFalse((root / "viewer").exists())

    def test_non_png_or_unsafe_screenshot_entries_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = ui_fixture(root)
            gd = evo / "gen-009"
            bad = b"not a png"
            (gd / "ui-evidence" / "S03.baseline-desktop.png").write_bytes(bad)
            m = json.loads((gd / "ui-evidence.json").read_text())
            m["files"]["S03.baseline-desktop.png"] = hashlib.sha256(bad).hexdigest()
            (gd / "ui-evidence.json").write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError, "UI evidence digest or format"):
                viewer.render(evo, root / "v1")
            m["files"] = {"../escape.png": "0" * 64}
            (gd / "ui-evidence.json").write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError, "invalid UI evidence entry"):
                viewer.render(evo, root / "v2")

    def test_changed_frozen_scenario_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evo = ui_fixture(root)
            (evo / "gen-009" / "frozen" / "scenarios" / "S-ux_product_design-03.md").write_text("edited after the freeze")
            with self.assertRaisesRegex(ValueError, "changed since the freeze"):
                viewer.render(evo, root / "viewer")

    def test_live_preview_is_opt_in_sandboxed_and_cannot_reach_the_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "viewer"
            viewer.render(ui_fixture(root), out, live_preview=True)
            page = (out / "gen-009-S03.html").read_text()
            self.assertIn('sandbox="allow-scripts"', page)
            self.assertNotIn("allow-same-origin", page)
            self.assertIn("frame-src &#39;self&#39;", page)
            self.assertIn("sandboxed, no-network preview frames", page)
            wrapper = (out / "preview-gen-009-S03-candidate.html").read_text()
            self.assertIn("connect-src &#x27;none&#x27;", wrapper)
            self.assertIn("default-src &#x27;none&#x27;", wrapper)
            self.assertNotIn("allow-same-origin", wrapper)
            self.assertIn("&lt;script&gt;document.title", wrapper)  # arm page is data inside srcdoc, never inlined as markup
            self.assertNotIn("<script", wrapper)
            self.assertEqual(stat.S_IMODE((out / "preview-gen-009-S03-baseline.html").stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
