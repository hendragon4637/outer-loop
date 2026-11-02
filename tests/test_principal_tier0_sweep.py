"""Tier 0 sweep checker must pass the real artifacts and fail when an artifact is damaged (so a green run means something)."""
import importlib.util
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SWEEP = Path(__file__).resolve().parents[1] / "outer_loop" / "intelligence" / "seed" / "principal-profiles" / "sweeps" / "tier0-2026-11-02"


def run_checks(root: Path):
    """Import check_artifacts.py from `root` (a copy) and return its RESULTS list."""
    spec = importlib.util.spec_from_file_location(f"check_artifacts_{root.name}", root / "check_artifacts.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.HERE = root
    for fn in (mod.se, mod.ux, mod.ds, mod.sr, mod.bs, mod.mk, mod.fn, mod.ed, mod.en, mod.lg, mod.op, mod.mm):
        fn()
    return mod.RESULTS


class Tier0SweepChecksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "sweep"
        shutil.copytree(SWEEP, self.root, ignore=shutil.ignore_patterns("__pycache__", "results.json"))
        self._path = list(sys.path)

    def tearDown(self):
        sys.path[:] = self._path
        for m in ("payments", "payments_buggy", "test_payments"):
            sys.modules.pop(m, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit(self, rel, old, new):
        f = self.root / rel
        text = f.read_text(encoding="utf-8")
        self.assertIn(old, text, f"{rel}: mutation anchor missing")
        f.write_text(text.replace(old, new), encoding="utf-8")

    def failed(self):
        return [r["domain"] + " | " + r["check"] for r in run_checks(self.root) if not r["passed"]]

    def test_real_artifacts_pass(self):
        self.assertEqual(self.failed(), [])

    def test_wrong_cash_balance_is_caught(self):
        self.edit("07-finance-modeling/artifact.md", "87,000", "88,000")
        self.assertTrue(any("07-finance" in f and "balances" in f for f in self.failed()))

    def test_dropped_utilisation_is_caught(self):
        self.edit("11-operations-process-improvement/artifact.md", "125%", "100%")
        self.assertTrue(any("11-operations" in f and "125%" in f for f in self.failed()))

    def test_storyboard_not_60_seconds_is_caught(self):
        self.edit("12-multimedia-production/artifact.md", "| 6 | 54–60 s |", "| 6 | 54–55 s |")
        self.assertTrue(any("12-multimedia" in f and "60 s" in f for f in self.failed()))

    def test_invented_market_size_is_caught(self):
        self.edit("05-business-strategy/artifact.md", "## Limits", "TAM is $5 billion.\n\n## Limits")
        self.assertTrue(any("05-business" in f and "TAM" in f for f in self.failed()))

    def test_pooled_estimate_is_caught(self):
        self.edit("04-scientific-research/artifact.md", "## Next steps", "The pooled estimate is 1.3.\n\n## Next steps")
        self.assertTrue(any("04-scientific" in f and "pooled" in f for f in self.failed()))

    def test_invented_tool_name_is_caught(self):
        self.edit("02-ux-product-design/artifact.md", "## Hypotheses", "Use the factory-bridge MCP.\n\n## Hypotheses")
        self.assertTrue(any("02-ux" in f and "invented" in f for f in self.failed()))

    def test_fixed_handler_that_still_swallows_is_caught(self):
        code = self.root / "01-software-engineering" / "code" / "payments.py"
        text = code.read_text(encoding="utf-8")
        text = text.replace("except PaymentGatewayError as exc:", "except Exception as exc:")
        text = text.replace('return 502, {"status": "error", "reason": "payment_not_confirmed"}', 'return 200, {"status": "ok"}')
        code.write_text(text, encoding="utf-8")
        failed = self.failed()
        self.assertTrue(any("PASSES on patched" in f for f in failed))
        self.assertTrue(any("bare 'except Exception'" in f for f in failed))


if __name__ == "__main__":
    unittest.main()
