"""The pack validator must pass the real pack and fail on each kind of defect (so a green run means something)."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1] / "outer_loop" / "intelligence" / "seed" / "principal-profiles" / "v0.1"
spec = importlib.util.spec_from_file_location("validate_pack", PACK / "scripts" / "validate_pack.py")
vp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vp)


class PrincipalPackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pack = self.tmp / "pack"
        shutil.copytree(PACK, self.pack, ignore=shutil.ignore_patterns("scripts", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def errors(self):
        return vp.validate(self.pack)[0]

    def test_real_pack_is_clean(self):
        errors, records, _ = vp.validate(PACK)
        self.assertEqual(errors, [])
        self.assertEqual(len(records), 12)
        self.assertTrue(all(r["source"]["type"] and isinstance(r["inputs"], dict) for r in records))

    def test_ratified_status_is_rejected(self):
        m = json.loads((self.pack / "manifest.json").read_text())
        m["profiles"][0]["status"] = "approved"
        (self.pack / "manifest.json").write_text(json.dumps(m))
        self.assertTrue(any("status" in e for e in self.errors()))

    def test_deployed_state_is_rejected(self):
        m = json.loads((self.pack / "manifest.json").read_text())
        m["deployment_state"] = "live"
        (self.pack / "manifest.json").write_text(json.dumps(m))
        self.assertTrue(any("deployment_state" in e for e in self.errors()))

    def test_missing_profile_file(self):
        (self.pack / "profiles" / "03-data-science.md").unlink()
        self.assertTrue(any("03-data-science" in e and "missing" in e for e in self.errors()))

    def test_missing_section(self):
        f = self.pack / "profiles" / "01-software-engineering.md"
        f.write_text(f.read_text().replace("## Connection test plan", "## Something else"))
        self.assertTrue(any("Connection test plan" in e for e in self.errors()))

    def test_credential_like_string(self):
        f = self.pack / "profiles" / "02-ux-product-design.md"
        f.write_text(f.read_text() + "\nkey: ghp_" + "a" * 36 + "\n")
        self.assertTrue(any("credential" in e for e in self.errors()))

    def test_no_core_reference(self):
        f = self.pack / "profiles" / "04-scientific-research.md"
        f.write_text(f.read_text().replace("Principal Core", "X").replace("PRINCIPAL_CORE", "X"))
        self.assertTrue(any("Principal Core" in e for e in self.errors()))


if __name__ == "__main__":
    unittest.main()
