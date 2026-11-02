"""The v0.2 pack validator must pass the real pack and fail on each kind of defect (so a green run means something)."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

PACK = Path(__file__).resolve().parents[1] / "outer_loop" / "intelligence" / "seed" / "principal-profiles" / "v0.2"
spec = importlib.util.spec_from_file_location("validate_pack_v02", PACK / "scripts" / "validate_pack.py")
vp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vp)


class PrincipalPackV02Test(unittest.TestCase):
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
        errors, _warns, profiles, sources, _ = vp.validate(PACK)
        self.assertEqual(errors, [])
        self.assertEqual(len(profiles), 12)
        self.assertEqual(len(sources), 60)
        self.assertTrue(all(r["source"]["type"] and isinstance(r["inputs"], dict) for r in profiles + sources))

    def test_tampered_file_breaks_manifest(self):
        self.edit("README.md", lambda t: t + "\nextra\n")
        self.assertTrue(any("README.md" in e and "MANIFEST" in e for e in self.errors()))

    def test_unlisted_file(self):
        (self.pack / "EXTRA.md").write_text("x")
        self.assertTrue(any("EXTRA.md" in e for e in self.errors()))

    def test_missing_profile(self):
        (self.pack / "profiles" / "03-data-science.md").unlink()
        self.assertTrue(any("03-data-science" in e for e in self.errors()))

    def test_tool_not_in_registry(self):
        self.edit("profiles/01-software-engineering.md", lambda t: t.replace("[Git](", "[Gitt]("))
        self.assertTrue(any("'Gitt' not in SOURCE_REGISTRY" in e for e in self.errors()))

    def test_tool_url_differs(self):
        self.edit("profiles/01-software-engineering.md", lambda t: t.replace("https://git-scm.com/docs", "https://example.com/git"))
        self.assertTrue(any("url differs" in e for e in self.errors()))

    def test_invented_tool_name(self):
        self.edit("PRINCIPAL_CORE.md", lambda t: t + "\nUse the factory-bridge MCP.\n")
        self.assertTrue(any("invented" in e for e in self.errors()))

    def test_credential_like_string(self):
        self.edit("profiles/02-ux-product-design.md", lambda t: t + "\nkey: ghp_" + "a" * 36 + "\n")
        self.assertTrue(any("credential" in e for e in self.errors()))

    def test_missing_section(self):
        self.edit("profiles/04-scientific-research.md", lambda t: t.replace("## Exact setup checklist", "## Other"))
        self.assertTrue(any("Exact setup checklist" in e for e in self.errors()))


if __name__ == "__main__":
    unittest.main()
