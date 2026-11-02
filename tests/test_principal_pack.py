"""The v0.3 pack validator must pass the real pack and fail on each kind of defect (so a green run means something)."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1] / "outer_loop" / "intelligence" / "seed" / "principal-profiles" / "v0.3"
spec = importlib.util.spec_from_file_location("validate_pack_v03", PACK / "scripts" / "validate_pack.py")
vp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vp)


class PrincipalPackV03Test(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pack = self.tmp / "pack"
        shutil.copytree(PACK, self.pack, ignore=shutil.ignore_patterns("scripts", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def errors(self):
        return vp.validate(self.pack)[0]

    def edit(self, rel, fn):
        f = self.pack / rel
        f.write_text(fn(f.read_text()))

    def test_real_pack_is_clean(self):
        errors, _warns, domains, sources, _ = vp.validate(PACK)
        self.assertEqual(errors, [])
        self.assertEqual(len(domains), 12)
        self.assertGreater(len(sources), 12)
        self.assertTrue(all(r["source"]["type"] and isinstance(r["inputs"], dict) for r in domains + sources))
        self.assertTrue(all(r["inputs"]["verified_live"] is False for r in sources))

    def test_tampered_file_breaks_manifest(self):
        self.edit("README.md", lambda t: t + "\nextra\n")
        self.assertTrue(any("README.md" in e and "MANIFEST" in e for e in self.errors()))

    def test_unlisted_file(self):
        (self.pack / "EXTRA.md").write_text("x")
        self.assertTrue(any("EXTRA.md" in e for e in self.errors()))

    def test_missing_domain(self):
        (self.pack / "domains" / "03-data-science-ml.md").unlink()
        self.assertTrue(any("03-data-science-ml" in e for e in self.errors()))

    def test_missing_section(self):
        self.edit("domains/04-scientific-research.md", lambda t: t.replace("## Failure / fallback plan", "## Other"))
        self.assertTrue(any("Failure / fallback plan" in e for e in self.errors()))

    def test_claims_installed(self):
        self.edit("domains/01-software-engineering.md", lambda t: t.replace("not installed", "installed"))
        self.assertTrue(any("not installed" in e for e in self.errors()))

    def test_missing_gate(self):
        self.edit("domains/02-ux-product-design.md", lambda t: t.replace("G4", "Gx"))
        self.assertTrue(any("gates missing" in e for e in self.errors()))

    def test_non_https_url(self):
        self.edit("domains/05-business-strategy.md", lambda t: t + "\nsee http://example.com/x\n")
        self.assertTrue(any("non-https" in e for e in self.errors()))

    def test_invented_tool_name(self):
        self.edit("PRINCIPAL_CORE_OPERATIONS.md", lambda t: t + "\nUse the factory-bridge MCP.\n")
        self.assertTrue(any("invented" in e for e in self.errors()))

    def test_credential_like_string(self):
        self.edit("domains/06-marketing-content.md", lambda t: t + "\nkey: ghp_" + "a" * 36 + "\n")
        self.assertTrue(any("credential" in e for e in self.errors()))

    def test_readme_promise_removed(self):
        self.edit("README.md", lambda t: t.replace("No custom MCP server", "Some MCP server"))
        self.assertTrue(any("No custom MCP server" in e for e in self.errors()))


if __name__ == "__main__":
    unittest.main()
