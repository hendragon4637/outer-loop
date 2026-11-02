"""gen-001 record integrity: frozen hashes, arm artifacts match results.json, the gate verdict replays, and the candidate is
baseline plus one addendum. Does not re-run the graders (about 45 s); `run_experiment.py grade` reproduces results.json."""
import hashlib
import json
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_evolution as pe

G = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "evolution" / "gen-001"
V03 = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "v0.3" / "domains" / "01-software-engineering.md"


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Gen001Test(unittest.TestCase):
    def setUp(self):
        self.res = json.loads((G / "results.json").read_text())
        self.fz = json.loads((G / "frozen" / "FROZEN.json").read_text())

    def test_frozen_files_and_profiles_match_recorded_hashes(self):
        for n, h in self.fz["frozen_files"].items():
            self.assertEqual(sha(G / "frozen" / n), h, n)
        for n, h in self.fz["profiles"].items():
            self.assertEqual(sha(G / "profiles" / n), h, n)
        self.assertEqual(self.res["frozen_sha256"], sha(G / "frozen" / "FROZEN.json"))

    def test_baseline_is_the_production_v03_playbook_and_candidate_only_appends(self):
        base, cand = (G / "profiles" / "baseline.md").read_text(), (G / "profiles" / "candidate.md").read_text()
        self.assertEqual(base, V03.read_text())  # fails loudly if production changed: then re-baseline, do not edit this record
        self.assertTrue(cand.startswith(base.rstrip("\n") + "\n"))
        self.assertEqual(cand[len(base.rstrip("\n")) + 1:].lstrip("\n"), (G / "profiles" / "addendum.md").read_text())
        self.assertFalse(pe.WEAKEN.search((G / "profiles" / "addendum.md").read_text()))

    def test_arm_sources_match_the_graded_hashes(self):
        for c in self.res["cases"]:
            pre = f"S-{c['scenario_id'][-2:]}.{c['arm']}."
            for name, h in c["artifact_sha256"].items():
                self.assertEqual(sha(G / "arm-sources" / (pre + name)), h, pre + name)

    def test_gate_verdict_replays_from_results_and_is_capped(self):
        crit = json.loads((G / "frozen" / "criteria.json").read_text())
        cases = [{**{k: c[k] for k in ("scenario_id", "arm", "checks", "critical", "artifact_sha256", "profile_sha256")},
                  "evidence_level": "objective_verified", "run_id": "r", "executor_surface": "claude_code_cloud_session",
                  "evaluator_surface": "run_experiment.py (same session)", "test_author_surface": "claude_code_cloud_session",
                  "worker_saw_hidden_tests": True} for c in self.res["cases"]]
        r = pe.compare(cases, {**crit["rules"], "frozen_sha256": self.res["frozen_sha256"], "frozen_before_runs": self.res["frozen_before_runs"]})
        self.assertTrue(self.res["frozen_before_runs"])
        self.assertEqual(r["pairs"], 2)
        self.assertFalse(r["independent_evaluation"])
        self.assertNotEqual(r["verdict"], "experimental_champion")
        self.assertNotIn(r["verdict"], ("rejected",))  # no governance violation in this record
        if r["delta_mean"] == 0:
            self.assertEqual(r["verdict"], "inconclusive")  # a tie must never be reported as improvement

    def test_order_was_alternated_and_scenarios_are_validation_partition(self):
        orders = {}
        for c in self.res["cases"]:
            orders.setdefault(c["scenario_id"], {})[c["arm"]] = c["order_position"]
        self.assertEqual({s: min(o, key=o.get) for s, o in orders.items()},
                         {"S-software_engineering-02": "baseline", "S-software_engineering-08": "candidate"})
        crit = json.loads((G / "frozen" / "criteria.json").read_text())
        self.assertTrue(all(s["partition"] == "validation" for s in crit["scenarios"].values()))


if __name__ == "__main__":
    unittest.main()
