"""Pins the recorded generations gen-002..gen-004 (real experiments, not fixtures): freeze order, revealed hidden tests equal their commitments,
sealed arm bundles unchanged, attestation still verifies, and each stored decision replays from its stored signals under the current rules.
Passing means the record has not been altered since it was written. It says nothing about any playbook being better."""
import json
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_continuation as pc
from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence import principal_experiment as px

EVO = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "evolution"
GENS = ["gen-002", "gen-003", "gen-004", "gen-005"]
EXPECT = {  # what the frozen rules decided, as recorded
    "gen-002": ("provisional", "confirm_on_fresh_scenarios"),
    "gen-003": ("inconclusive", "escalate_difficulty"),
    "gen-004": ("rejected", "rollback_and_narrow"),
    "gen-005": ("provisional", "stop_budget"),
}
RUNS_BEFORE = {"gen-005": 4}  # gen-005 ran with the 4-generation budget already spent; others replay from 0


class GenRecords(unittest.TestCase):
    def test_record_integrity(self):
        for gid in GENS:
            with self.subTest(gen=gid):
                g = px.Gen(EVO / gid)
                fz = g.read("FROZEN.json")
                for name, h in fz["hidden_commitments"].items():  # revealed after grading: must equal the pre-arm commitment
                    self.assertEqual(px.sha_file(g.frozen / "hidden" / name), h, name)
                ok, why = px.verify_attestation(g)
                self.assertTrue(ok, why)
                att = g.read("attestation.json")
                self.assertTrue(att["hidden_commitments_verified"])
                self.assertFalse(att["hidden_tracked_in_repo_at_grading"])
                self.assertEqual(pe.sha(json.dumps(sorted(px.arm_files(g).items()))), g.read("ARMS.json")["bundle_sha256"])

    def test_freeze_precedes_arms_in_git(self):
        for gid in GENS:
            with self.subTest(gen=gid):
                ok, why = px.frozen_intact(px.Gen(EVO / gid))
                if why == ["git history cannot prove freeze-before-arms"]:
                    self.skipTest("no git history in this checkout")
                self.assertTrue(ok, why)

    def test_stored_decision_replays(self):
        for gid in GENS:
            with self.subTest(gen=gid):
                d = json.loads((EVO / gid / "decision.json").read_text(encoding="utf-8"))
                verdict, action = EXPECT[gid]
                self.assertEqual((d["signals"]["verdict"], d["decision"]["action"]), (verdict, action))
                again = pc.decide(d["signals"], {"mode": d["decision"]["mode"], "generations_run": RUNS_BEFORE.get(gid, 0)})
                self.assertEqual(again["action"], action)

    def test_gen004_regression_is_the_recorded_finding(self):
        d = json.loads((EVO / "gen-004" / "decision.json").read_text(encoding="utf-8"))
        self.assertEqual(d["decision"]["params"]["regressed"], ["G_failure_injection"])
        self.assertLess(d["signals"]["delta"], 0)
        self.assertEqual(d["confidence"]["band"], "medium")
        # a rejected candidate must never be a champion in the exported lineage
        ev = json.loads((EVO / "evolution.json").read_text(encoding="utf-8"))
        cand = ev["generations"][-1]["candidate_profile"]
        champs = {c["champion"] for c in ev["coverage"] if c["champion"]}
        self.assertNotIn(cand, champs)

    def test_gen003_recorded_confidence_overclaim_is_disclosed_not_rewritten(self):
        # the ceiling cap was added after gen-003 was recorded; the record keeps the original band so the correction stays visible
        d = json.loads((EVO / "gen-003" / "decision.json").read_text(encoding="utf-8"))
        self.assertEqual(d["confidence"]["band"], "high")
        text = (EVO / "RESEARCH_RECORD.md").read_text(encoding="utf-8")
        self.assertIn("gen-003", text)
        self.assertIn("overclaim", text)


if __name__ == "__main__":
    unittest.main()
