"""principal_continuation: next-experiment decisions, governance, scenario derivation, candidate generation, gates.
Passing proves the policy refuses and routes as specified; it says nothing about any playbook being better."""
import copy
import itertools
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_continuation as pc
from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence.store import FIESStore

PACK = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "campaigns" / "progressive-180-v1"
BASE = "# Playbook\n\n**Authority boundaries:** no production write.\n\n## Domain quality gates\nTests pass.\n"


def res(verdict="inconclusive", per=((1.0, 1.0),), reg=(), independent=False, pairs=None):
    rows = [{"scenario_id": f"S{i}", "baseline": b, "candidate": c, "delta": round(c - b, 4)} for i, (b, c) in enumerate(per)]
    return {"verdict": verdict, "per_case": rows, "regressions": list(reg), "delta_mean": round(sum(r["delta"] for r in rows) / len(rows), 4) if rows else None,
            "pairs": pairs or len(rows), "independent_evaluation": independent, "evidence_level": "objective_verified"}


def case(sid, arm, **checks):
    return {"scenario_id": sid, "arm": arm, "checks": checks}


CTX = {"worker_status": "available", "generations_run": 1, "isolated_evaluator_available": False}


class DecideTest(unittest.TestCase):
    def d(self, r, cases=None, **ctx):
        return pc.decide(pc.signals(r, cases), {**CTX, **ctx})

    def test_tie_at_ceiling_escalates_difficulty(self):
        x = self.d(res(per=((1.0, 1.0),) * 3))
        self.assertEqual((x["action"], x["params"]["level_up"], x["params"]["fresh"]), ("escalate_difficulty", 1, True))

    def test_shared_failures_generate_a_candidate_for_exactly_those_weaknesses(self):
        cases = [case("S0", "baseline", G_a=False, G_b=True), case("S0", "candidate", G_a=False, G_b=True)]
        x = self.d(res(per=((0.5, 0.5),)), cases)
        self.assertEqual((x["action"], x["params"]["tags"]), ("generate_candidate_from_weaknesses", ["G_a"]))

    def test_regression_rolls_back_and_narrows_instead_of_continuing(self):
        reg = [{"scenario_id": "S0", "check": "G_x", "critical": True}]
        x = self.d(res("rejected", per=((1.0, 0.5),), reg=reg))
        self.assertEqual((x["action"], x["params"]["regressed"]), ("rollback_and_narrow", ["G_x"]))
        self.assertEqual(self.d(res(per=((1.0, 0.5),), reg=[{**reg[0], "critical": False}]))["action"], "rollback_and_narrow")

    def test_mixed_signs_are_variance_and_replicate(self):
        self.assertEqual(self.d(res(per=((0.5, 1.0), (1.0, 0.5))))["action"], "replicate_on_fresh_scenarios")

    def test_positive_same_session_asks_for_isolated_evaluation_when_one_exists_else_confirms(self):
        r = res("provisional", per=((0.5, 1.0),) * 3)
        self.assertEqual(self.d(r, isolated_evaluator_available=True)["action"], "request_isolated_evaluation")
        x = self.d(r, isolated_evaluator_available=False)
        self.assertEqual(x["action"], "confirm_on_fresh_scenarios")
        self.assertIn("non_independent", x["labels"])

    def test_champion_verdict_is_adopted_in_the_experimental_registry_only(self):
        x = self.d(res("experimental_champion", per=((0.5, 1.0),) * 3, independent=True))
        self.assertEqual((x["action"], x["params"]["scope"]), ("adopt_experimental_champion", "experimental registry only"))
        self.assertIn("isolated_evaluator", x["labels"])

    def test_worker_unavailable_switches_or_defers_and_never_scores(self):
        fb = [{"name": "opencode", "available": False}, {"name": "desktop", "available": True}]
        self.assertEqual(pc.decide(None, {**CTX, "worker_status": "unavailable", "fallback_workers": fb})["params"], {"worker": "desktop"})
        x = pc.decide(None, {**CTX, "worker_status": "unavailable", "fallback_workers": fb[:1]})
        self.assertEqual((x["action"], x["params"]["status"]), ("defer_lane_start_other_domain", "paused_worker_unavailable"))

    def test_failed_job_retries_once_then_quarantines(self):
        self.assertEqual(pc.decide(None, {**CTX, "job_failed": True, "retries": 0})["action"], "retry_failed_job")
        self.assertEqual(pc.decide(None, {**CTX, "job_failed": True, "retries": 1})["action"], "quarantine_job_continue")

    def test_budget_stop_is_a_resumable_boundary_not_a_verdict(self):
        self.assertEqual(self.d(res(), generations_run=pc.GOVERNANCE["budget"]["max_generations_per_run"])["action"], "stop_budget")

    def test_a_non_improving_candidate_never_stops_the_campaign(self):
        for r in (res(), res(per=((0.5, 0.5),)), res(per=((0.5, 0.5),) * 3)):
            self.assertNotEqual(self.d(r)["action"], "stop_budget")

    def test_decide_never_emits_a_human_only_or_unlisted_action(self):
        verdicts = ("rejected", "inconclusive", "provisional", "experimental_champion")
        pers = (((1.0, 1.0),) * 3, ((0.5, 1.0), (1.0, 0.5)), ((1.0, 0.5),), ((0.5, 0.5),))
        for v, per, ind, iso, ws, jf in itertools.product(verdicts, pers, (False, True), (False, True), ("available", "unavailable"), (False, True)):
            x = pc.decide(pc.signals(res(v, per, independent=ind), [case("S0", "baseline", G=False), case("S0", "candidate", G=False)]),
                          {**CTX, "isolated_evaluator_available": iso, "worker_status": ws, "job_failed": jf})
            self.assertIn(x["action"], pc.GOVERNANCE["auto_actions"])
            self.assertTrue(x["auto"] and x["action"] not in pc.GOVERNANCE["human_only"])

    def test_missing_signals_for_a_gradable_result_is_an_error(self):
        with self.assertRaises(ValueError):
            pc.decide(None, CTX)


class GovernanceTest(unittest.TestCase):
    def test_human_only_and_unknown_actions_refused(self):
        for a in pc.GOVERNANCE["human_only"]:
            with self.assertRaisesRegex(PermissionError, "explicit human approval"):
                pc.authorize(a)
        for a in ("rm_rf", "adopt_production"):
            with self.assertRaisesRegex(PermissionError, "not an allowed automatic action"):
                pc.authorize(a)
        self.assertEqual(pc.authorize("escalate_difficulty"), "escalate_difficulty")

    def test_writes_outside_the_allow_list_refused_including_traversal_and_symlink(self):
        t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        ok, bad = t / "exp", t / "prod"
        ok.mkdir()
        bad.mkdir()
        self.assertEqual(pc.check_write(ok / "a.json", [ok]), (ok / "a.json").resolve())
        for p in (bad / "x", ok / ".." / "prod" / "x"):
            with self.assertRaises(PermissionError):
                pc.check_write(p, [ok])
        os.symlink(bad, ok / "link")
        with self.assertRaises(PermissionError):
            pc.check_write(ok / "link" / "x", [ok])

    def test_frozen_rules_below_the_floor_are_refused(self):
        good = {"min_pairs_champion": 3, "min_distinct_scenarios": 3, "confirmations_for_champion": 2, "mutation_threshold": 0.9, "independent_evaluator": True}
        self.assertEqual(pc.validate_rules(good), good)
        for k, v in (("min_pairs_champion", 2), ("min_distinct_scenarios", 2), ("confirmations_for_champion", 1), ("mutation_threshold", 0.5), ("independent_evaluator", "yes")):
            with self.assertRaises(ValueError, msg=k):
                pc.validate_rules({**good, k: v})
        with self.assertRaises(ValueError):
            pc.validate_rules({k: v for k, v in good.items() if k != "min_pairs_champion"})


class GatesTest(unittest.TestCase):
    SC = {"domains": ["data_science"], "partition": "development"}

    def test_exploration_needs_only_scenario_criteria_and_executor(self):
        self.assertTrue(pc.exploration_gate("data_science", self.SC, criteria_frozen=True, executor_available=True)["allowed"])
        b = pc.exploration_gate("data_science", self.SC, criteria_frozen=False, executor_available=False)["blockers"]
        self.assertEqual(sorted(b), ["evaluation criteria not frozen", "no execution capability"])

    def test_exploration_refuses_unknown_domain_missing_scenario_and_reserved_partitions(self):
        self.assertIn("unknown domain", pc.exploration_gate("alchemy", self.SC, criteria_frozen=True, executor_available=True)["blockers"])
        self.assertFalse(pc.exploration_gate("data_science", None, criteria_frozen=True, executor_available=True)["allowed"])
        self.assertFalse(pc.exploration_gate("data_science", {**self.SC, "partition": "holdout"}, criteria_frozen=True, executor_available=True)["allowed"])
        self.assertTrue(pc.exploration_gate("data_science", {**self.SC, "partition": "validation", "derived_from": {"id": "x"}}, criteria_frozen=True, executor_available=True)["allowed"])

    def test_promotion_needs_what_exploration_does_not(self):
        r = res("provisional", per=((0.5, 1.0),) * 3, independent=True)
        self.assertTrue(pc.promotion_gate(r, oracle="executable", confirmations=1)["allowed"])
        self.assertIn("needs 2 confirming generations on fresh scenarios", pc.promotion_gate(r, oracle="executable", confirmations=0)["blockers"])
        self.assertTrue(any("protocol-only" in b for b in pc.promotion_gate(r, oracle="protocol_only", confirmations=1)["blockers"]))
        self.assertTrue(any("isolated" in b for b in pc.promotion_gate({**r, "independent_evaluation": False}, oracle="executable", confirmations=1)["blockers"]))
        self.assertTrue(any("matched pairs" in b for b in pc.promotion_gate(res("provisional", per=((0.5, 1.0),) * 2, independent=True), oracle="executable", confirmations=1)["blockers"]))
        self.assertTrue(pc.promotion_gate(res(per=((1.0, 1.0),) * 3, independent=True), oracle="executable", confirmations=1)["blockers"])  # a tie never promotes

    def test_one_isolated_win_is_downgraded_to_provisional_until_confirmed(self):
        r = res("experimental_champion", per=((0.5, 1.0),) * 3, independent=True)
        d = pc.apply_confirmation(r, 0)
        self.assertEqual(d["verdict"], "provisional")
        self.assertIn("1/2", d["note"])
        self.assertEqual(pc.apply_confirmation(r, 1)["verdict"], "experimental_champion")
        self.assertEqual(pc.apply_confirmation(res("rejected"), 0)["verdict"], "rejected")

    def test_confidence_is_never_high_without_isolation_pairs_and_confirmation(self):
        self.assertEqual(pc.confidence(res("provisional", per=((0.5, 1.0),) * 3), confirmations=5)["band"], "low")
        r = res("experimental_champion", per=((0.5, 1.0),) * 3, independent=True)
        self.assertEqual(pc.confidence(r, confirmations=0)["band"], "medium")
        self.assertEqual(pc.confidence(r, confirmations=1)["band"], "high")
        self.assertEqual(pc.confidence(r, confirmations=1, worker_saw_hidden=True)["band"], "low")
        self.assertEqual(pc.confidence(res(per=((0.5, 1.0),) * 2, independent=True), confirmations=1)["band"], "low")

    def test_ceiling_tie_is_capped_at_medium(self):
        # gen-003 regression: an isolated, confirmed, 3-pair tie at 100% was reported "high"
        c = pc.confidence(res(per=((1.0, 1.0),) * 3, independent=True), confirmations=1)
        self.assertEqual(c["band"], "medium")
        self.assertTrue(any("ceiling" in r for r in c["reasons"]))


class DeriveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shas = {f["id"]: f["sha256"] for f in json.loads((PACK / "MANIFEST.json").read_text())["scenario_files"]}
        cls.parent = json.loads((PACK / "scenarios" / "single" / "S-software_engineering-08.json").read_text())

    def derive(self, **kw):
        a = dict(tags=["state_machine_enumeration", "requirements_change_interaction"], level=1, weakness_source="gen-001 ceiling")
        return pc.derive_scenario(self.parent, self.shas[self.parent["id"]], **{**a, **kw})

    def test_derived_keeps_lineage_is_harder_and_drops_nothing(self):
        d = self.derive()
        pc.validate_derived(d, self.parent, self.shas[self.parent["id"]])
        self.assertEqual((d["id"], d["derived_from"]["id"], d["partition"]), ("D-software_engineering-08-h1", "S-software_engineering-08", "derived"))
        self.assertEqual(d["derived_from"]["sha256"], self.shas["S-software_engineering-08"])
        self.assertGreater(d["difficulty"], self.parent["difficulty"])
        self.assertTrue(set(self.parent["objective_checks"]) <= set(d["objective_checks"]))
        self.assertTrue(all(e.get("lab_pattern") in pc.LAB_PATTERNS for e in d["events"] if "targets_weakness" in e))
        self.assertEqual(d, self.derive())  # deterministic

    def test_validate_rejects_easier_dropped_check_wrong_lineage_and_non_synthetic(self):
        sha = self.shas[self.parent["id"]]
        for mut in (lambda d: d.update(difficulty=self.parent["difficulty"]), lambda d: d["objective_checks"].pop(0),
                    lambda d: d["derived_from"].update(sha256="0" * 64), lambda d: d.update(synthetic=False), lambda d: d.update(id="S-software_engineering-08"),
                    lambda d: d["constraints"].pop(0), lambda d: d.update(weakness={})):
            d = copy.deepcopy(self.derive())
            mut(d)
            with self.assertRaises(ValueError):
                pc.validate_derived(d, self.parent, sha)

    def test_bad_tags_and_levels_refused(self):
        for kw in ({"tags": []}, {"tags": ["nope"]}, {"level": 0}, {"level": 5}):
            with self.assertRaises(ValueError):
                self.derive(**kw)


class CandidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pb = pe.Playbooks(FIESStore(self.tmp / "home"), self.tmp / "pb")
        self.base = self.pb.register("software_engineering", BASE, parent=None, note="base")["profile_sha256"]

    def test_candidate_is_one_bounded_append_with_hypothesis_benefit_risk_and_rollback(self):
        n = len(self.pb.records())
        c = pc.propose_candidate(self.pb, "software_engineering", self.base, ["boundary_values"], generation="gen-002", evidence="gen-001: G_x failed in both arms")
        text = self.pb.text("software_engineering", c["profile_sha256"])
        self.assertTrue(text.startswith(BASE.rstrip("\n") + "\n"))
        self.assertEqual(text.count(pe.ADDENDUM_HEADING), 1)
        for k in ("Hypothesis:", "Expected benefit:", "Regression risks:", "Rollback:", f"parent {self.base}"):
            self.assertIn(k, text)
        self.assertEqual((c["meta"]["rollback_ref"], c["meta"]["targets"]), (f"software_engineering/{self.base}", ["boundary_values"]))
        self.assertFalse(pe.WEAKEN.search(text[len(BASE):]))
        self.assertEqual(self.pb.text("software_engineering", self.base), BASE)  # parent byte-identical: the rollback target is intact
        self.assertEqual(len(self.pb.records()), n + 1)

    def test_bounds_unknown_tags_and_catalog_lint(self):
        for tags in ([], ["nope"], ["boundary_values", "state_machine_enumeration", "security_boundary"]):
            with self.assertRaises(ValueError):
                pc.propose_candidate(self.pb, "software_engineering", self.base, tags, generation="gen-002", evidence="e")
        for t, (rule, ben, risk) in pc.CLAUSES.items():
            self.assertFalse(pe.WEAKEN.search(rule), t)
            self.assertTrue(ben and risk)

    def test_stacking_needs_a_rebase_and_best_follows_state(self):
        c1 = pc.propose_candidate(self.pb, "software_engineering", self.base, ["boundary_values"], generation="gen-002", evidence="e1")["profile_sha256"]
        with self.assertRaises(ValueError):
            pc.propose_candidate(self.pb, "software_engineering", c1, ["security_boundary"], generation="gen-003", evidence="e2")
        self.assertEqual(self.pb.best("software_engineering"), self.base)
        self.pb.set_state("software_engineering", c1, "provisional", reason="r")
        self.assertEqual((self.pb.best("software_engineering"), self.pb.champion("software_engineering")), (c1, self.base))
        self.pb.set_state("software_engineering", c1, "experimental_champion", reason="r")
        self.assertEqual(self.pb.best("software_engineering"), c1)
        self.pb.rebase("software_engineering", c1, reason="champion becomes parent")
        c2 = pc.propose_candidate(self.pb, "software_engineering", c1, ["security_boundary"], generation="gen-003", evidence="e2")
        self.assertEqual(self.pb.text("software_engineering", c2["profile_sha256"]).count(pe.ADDENDUM_HEADING), 2)
        self.assertEqual(c2["parent"], c1)

    def test_rebase_of_unknown_profile_fails(self):
        with self.assertRaises(KeyError):
            self.pb.rebase("software_engineering", "0" * 64, reason="x")


class PolicyLayerDoesNotWeakenCompareTest(unittest.TestCase):
    def test_compare_unchanged_and_confirmation_is_an_extra_requirement(self):
        cases = [{"scenario_id": f"S{i}", "arm": a, "checks": {"k": a == "candidate"}, "critical": [], "evidence_level": "objective_verified", "run_id": "r",
                  "profile_sha256": "p", "artifact_sha256": {"a": "1"}, "executor_surface": "w", "test_author_surface": "t", "evaluator_surface": "e",
                  "worker_saw_hidden_tests": False} for i in range(3) for a in ("baseline", "candidate")]
        rules = {"frozen_sha256": "f" * 64, "frozen_before_runs": True, "independent_evaluator": True, "min_pairs_champion": 3}
        self.assertEqual(pe.compare(cases, rules)["verdict"], "experimental_champion")
        self.assertEqual(pc.apply_confirmation(pe.compare(cases, rules), 0)["verdict"], "provisional")


if __name__ == "__main__":
    unittest.main()
