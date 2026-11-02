"""Progressive 180-scenario pack: integrity, deterministic partitions, tamper detection, and the run-id hardening.
Passing proves the files are intact and the register script behaves; it says nothing about any scenario being run."""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CAMP = Path(__file__).resolve().parents[1] / "outer_loop" / "intelligence" / "seed" / "principal-profiles" / "campaigns"
spec = importlib.util.spec_from_file_location("register_pack_t", CAMP / "register_pack.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)
PACK = CAMP / "progressive-180-v1"


class Pack180Test(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_real_pack_is_clean(self):
        errors, records, _, _ = rp.build()
        self.assertEqual(errors, [])
        self.assertEqual(len(records), 180)
        self.assertTrue(all(r["inputs"]["public_rubric_not_secret"] for r in records))

    def test_partitions_are_stable_and_follow_policy(self):
        _, a, _, fr = rp.build()
        _, b, _, _ = rp.build()
        self.assertEqual([r["inputs"]["partition"] for r in a], [r["inputs"]["partition"] for r in b])
        share = {p: sum(r["inputs"]["partition"] == p for r in a) / 180 for p in rp.ORDER}
        for p in rp.ORDER:  # 180 hashed ids: loose tolerance, catches a broken cut not sampling noise
            self.assertAlmostEqual(share[p], fr[p], delta=0.08, msg=p)
        self.assertEqual(rp.partition("x", 1, fr), rp.partition("x", 1, fr))

    def test_edited_scenario_is_caught(self):
        copy = self.tmp / "pack"
        shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("__pycache__", "local-state"))
        f = copy / "scenarios" / "single" / "S-software_engineering-01.json"
        f.write_text(f.read_text().replace("Inventory reservation", "Inventory reservations"))
        errors, _, _, _ = rp.build(copy)
        self.assertTrue(any("S-software_engineering-01" in e and "sha256" in e for e in errors))

    def test_non_synthetic_or_gold_scenario_is_caught(self):
        copy = self.tmp / "pack"
        shutil.copytree(PACK, copy, ignore=shutil.ignore_patterns("__pycache__", "local-state"))
        f = copy / "scenarios" / "single" / "S-software_engineering-01.json"
        d = json.loads(f.read_text())
        d["evaluation_truth"] = "gold"
        f.write_text(json.dumps(d, indent=2) + "\n")
        m = json.loads((copy / "MANIFEST.json").read_text())
        for x in m["scenario_files"]:
            if x["id"] == d["id"]:
                x["sha256"] = rp.sha(f.read_bytes())
        (copy / "MANIFEST.json").write_text(json.dumps(m))
        errors, _, _, _ = rp.build(copy)
        self.assertTrue(any("not_gold" in e for e in errors))

    def test_unsafe_run_id_rejected_and_nothing_written_outside_state(self):
        state = self.tmp / "state" / "c.sqlite3"
        p = subprocess.run([sys.executable, str(PACK / "scripts" / "campaign.py"), "--state", str(state), "begin",
                            "S-software_engineering-01", "--run-id", "../../evil"], capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Unsafe run id", p.stderr)
        self.assertFalse((self.tmp / "evil").exists())
        ok = subprocess.run([sys.executable, str(PACK / "scripts" / "campaign.py"), "--state", str(state), "begin",
                             "S-software_engineering-01", "--run-id", "run-ok_1"], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertTrue((self.tmp / "state" / "runs" / "run-ok_1" / "scenario.json").exists())


class Stage1RunTest(unittest.TestCase):
    RUN = CAMP / "stage1-runs" / "runs" / "S-software_engineering-01-r1-20261102"

    def test_recorded_scenario_matches_manifest_and_ledger_is_not_completed(self):
        m = {x["id"]: x for x in json.loads((PACK / "MANIFEST.json").read_text())["scenario_files"]}
        self.assertEqual(rp.sha((self.RUN / "scenario.json").read_bytes()), m["S-software_engineering-01"]["sha256"])
        events = json.loads((CAMP / "stage1-runs" / "ledger-events.json").read_text())
        self.assertEqual([e["kind"] for e in events], ["begun", "status_needs_review"])  # never claimed 'completed'

    def test_acceptance_suite_still_passes(self):
        p = subprocess.run([sys.executable, str(self.RUN / "tests" / "acceptance_reservations.py")], capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.assertIn("Ran 15 tests", p.stderr)


if __name__ == "__main__":
    unittest.main()
