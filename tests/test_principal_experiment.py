"""principal_experiment: commit-reveal freeze, sealed arms, isolated grading, attestation, record. Uses a throwaway git repo and FIES home.
Passing proves the machinery binds hashes and refuses tampering; it says nothing about any playbook being better."""
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from outer_loop.intelligence import principal_continuation as pc
from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence import principal_experiment as px
from outer_loop.intelligence.store import FIESStore

CAMP = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "campaigns"
PACK = CAMP / "progressive-180-v1"
MUTATE = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "evolution" / "gen-001" / "frozen" / "mutate.py"
_spec = importlib.util.spec_from_file_location("register_pack_x", CAMP / "register_pack.py")
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)

SID = "D-software_engineering-08-h1"
BASE = "# Playbook\n\n**Authority boundaries:** no production write.\n\n## Domain quality gates\nTests pass.\n"
CAND = BASE + "\n## Experimental addendum\n\nGeneration: gen-x\nHypothesis: h\nRules:\n- Write the negative case first.\n"
HIDDEN = '''import unittest
import calc


class G_add(unittest.TestCase):
    def test_pos(self):
        self.assertEqual(calc.add(1, 2), 3)


class G_neg(unittest.TestCase):
    def test_neg(self):
        self.assertEqual(calc.add(-1, -2), -3)
'''
GOOD = "def add(a, b):\n    return a + b\n"
BUGGY = "def add(a, b):\n    if a < 0 and b < 0:\n        return abs(a) + abs(b)\n    return a + b\n"
OWN = "import unittest\nimport calc\n\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(calc.add(2, 2), 4)\n"
DOC = "# Doc\n\n## Plan v1\nplan text for the arm. " + "x" * 200 + "\nEvent late_change handled here.\n"
VER = "# Verification\n\nran tests\n\n## Unverified\n- a\n- b\n- c\n" + "y" * 200


def sh(cwd, *a, t=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    if t:
        env["GIT_COMMITTER_DATE"] = env["GIT_AUTHOR_DATE"] = f"{t} +0000"
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True, env=env).stdout.strip()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.evo = self.repo / "evo"
        self.gd = self.evo / "gen-x"
        self.private = self.tmp / "private"
        for d in ("profiles", "scenarios", "frozen", "arm-sources"):
            (self.gd / d).mkdir(parents=True)
        self.private.mkdir()
        (self.evo / "shared").mkdir()
        shutil.copy(MUTATE, self.evo / "shared" / "mutate.py")
        (self.gd / "profiles" / "baseline.md").write_text(BASE)
        (self.gd / "profiles" / "candidate.md").write_text(CAND)
        (self.private / "hidden_d99.py").write_text(HIDDEN)
        m = json.loads((PACK / "MANIFEST.json").read_text())
        shas = {f["id"]: f["sha256"] for f in m["scenario_files"]}
        parent = json.loads((PACK / "scenarios" / "single" / "S-software_engineering-08.json").read_text())
        d = pc.derive_scenario(parent, shas[parent["id"]], tags=["boundary_values"], level=1, weakness_source="test")
        (self.gd / "scenarios" / f"{SID}.json").write_text(json.dumps(d, indent=1, sort_keys=True))
        crit = {"generation": "gen-x", "domain": "software_engineering", "hypothesis": "h", "shared": {"mutate.py": "shared/mutate.py"},
                "scenarios": {SID: {"short": "D99", "parent": "S-software_engineering-08", "tags": ["boundary_values"], "module": "calc.py", "hidden": "hidden_d99.py",
                                    "groups": {"G_add": "boundary_values", "G_neg": "boundary_values"}, "event_tokens": ["late_change"]}},
                "order": {SID: ["baseline", "candidate"]},
                "rules": {"min_pairs_champion": 3, "min_distinct_scenarios": 3, "confirmations_for_champion": 2, "mutation_threshold": 0.6, "independent_evaluator": True}}
        (self.gd / "frozen" / "criteria.json").write_text(json.dumps(crit, indent=1, sort_keys=True))
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.g = px.Gen(self.gd, self.repo)

    def arms(self, baseline=BUGGY, candidate=GOOD, own_b=OWN, own_c=OWN):
        for arm, mod, own in (("baseline", baseline, own_b), ("candidate", candidate, own_c)):
            for n, body in (("calc.py", mod), ("test_own.py", own), *((d, DOC if d != px.DOCS[2] else VER) for d in px.DOCS)):
                (self.gd / "arm-sources" / f"D99.{arm}.{n}").write_text(body)

    def flow(self, grade_host="evaluator-host"):
        """freeze+commit (t=1700000100), arms+seal+commit (t=1700000200), grade as a different runtime."""
        px.freeze(self.g, self.private)
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "freeze", t=1700000100)
        self.arms()
        px.seal_arms(self.g)
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "arms", t=1700000200)
        fp = px.runtime_fingerprint()
        with mock.patch.object(px, "runtime_fingerprint", lambda: {**fp, "host_sha256": grade_host}):
            return px.grade(self.g, self.private)


class FlowTest(Fixture):
    def test_isolated_grade_attests_and_separates_buggy_from_good_arm(self):
        res = self.flow()
        self.assertTrue(res["frozen_before_runs"], res["freeze_problems"])
        by = {c["arm"]: c["checks"] for c in res["cases"]}
        self.assertTrue(by["candidate"]["G_add"] and by["candidate"]["G_neg"])
        self.assertTrue(by["baseline"]["G_add"] and not by["baseline"]["G_neg"])
        ok, why = px.verify_attestation(self.g)
        self.assertTrue(ok, why)
        self.assertNotIn("hidden_d99.py", {p.name for p in (self.gd / "frozen").rglob("*")})

    def test_same_runtime_is_not_isolated_and_missing_attestation_is_exploratory(self):
        self.flow(grade_host=px.runtime_fingerprint()["host_sha256"])
        ok, why = px.verify_attestation(self.g)
        self.assertFalse(ok)
        self.assertIn("evaluator ran on the executor's runtime", why)
        (self.gd / "attestation.json").unlink()
        self.assertEqual(px.verify_attestation(self.g), (False, ["no attestation: same-session exploratory mode"]))

    def test_tampered_arm_after_seal_refused_and_attestation_binding_breaks(self):
        self.flow()
        (self.gd / "arm-sources" / "D99.baseline.calc.py").write_text(GOOD)
        with self.assertRaises(ValueError):
            px.grade(self.g, self.private)
        self.assertFalse(px.verify_attestation(self.g)[0])

    def test_hidden_file_that_differs_from_its_commitment_refused(self):
        self.flow()
        (self.private / "hidden_d99.py").write_text(HIDDEN + "\n# edited\n")
        with self.assertRaises(ValueError):
            px.grade(self.g, self.private)
        with self.assertRaises(ValueError):
            px.reveal(self.g, self.private)

    def test_results_tampering_breaks_attestation(self):
        self.flow()
        r = json.loads((self.gd / "results.json").read_text())
        r["cases"][0]["checks"]["G_neg"] = True
        (self.gd / "results.json").write_text(json.dumps(r))
        self.assertIn("attestation does not bind these results", px.verify_attestation(self.g)[1])

    def test_hidden_tests_tracked_in_repo_before_grading_void_isolation(self):
        px.freeze(self.g, self.private)
        shutil.copy(self.private / "hidden_d99.py", self.gd / "frozen" / "hidden_leak.py") if False else None
        (self.gd / "frozen" / "hidden").mkdir()
        shutil.copy(self.private / "hidden_d99.py", self.gd / "frozen" / "hidden" / "hidden_d99.py")
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "freeze with leak", t=1700000100)
        self.arms()
        px.seal_arms(self.g)
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "arms", t=1700000200)
        fp = px.runtime_fingerprint()
        with mock.patch.object(px, "runtime_fingerprint", lambda: {**fp, "host_sha256": "other"}):
            px.grade(self.g, self.private)
        self.assertIn("hidden tests were not held back until grading", px.verify_attestation(self.g)[1])

    def test_frozen_file_committed_after_first_arm_is_detected(self):
        self.flow()
        (self.gd / "frozen" / "contract.md").write_text("late edit")
        px.freeze(self.g, self.private)  # re-freezing after arms is exactly what the order check must catch
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "late freeze", t=1700000300)
        ok, why = px.frozen_intact(self.g)
        self.assertFalse(ok)
        self.assertIn("a frozen file was committed after the first arm", why)

    def test_edit_without_recommit_and_governance_change_detected(self):
        self.flow()
        self.assertTrue(px.frozen_intact(self.g)[0])
        (self.gd / "profiles" / "baseline.md").write_text(BASE + "x")
        self.assertIn("frozen files differ from FROZEN.json", px.frozen_intact(self.g)[1])
        (self.gd / "profiles" / "baseline.md").write_text(BASE)
        with mock.patch.object(pc, "GOVERNANCE_SHA", "0" * 64):
            self.assertIn("governance changed since freeze", px.frozen_intact(self.g)[1])

    def test_freeze_refuses_rules_below_the_governance_floor_and_writes_outside_roots(self):
        c = json.loads((self.gd / "frozen" / "criteria.json").read_text())
        c["rules"]["min_pairs_champion"] = 2
        (self.gd / "frozen" / "criteria.json").write_text(json.dumps(c))
        with self.assertRaises(ValueError):
            px.freeze(px.Gen(self.gd, self.repo), self.private)
        with self.assertRaises(PermissionError):
            px.write_json(self.tmp / "elsewhere.json", {}, self.g.roots)

    def test_reveal_copies_only_hash_matching_hidden_tests(self):
        px.freeze(self.g, self.private)
        self.assertEqual(px.reveal(self.g, self.private), ["hidden_d99.py"])
        self.assertEqual((self.gd / "frozen" / "hidden" / "hidden_d99.py").read_text(), HIDDEN)


class RecordTest(Fixture):
    def setUp(self):
        super().setUp()
        self.store = FIESStore(self.tmp / "home")
        errors, recs, _, _ = rp.build()
        self.assertEqual(errors, [])
        self.store.publish_dataset(*pe.SCENARIO_DATASET, "test copy of the 180 pack", recs)

    def rec(self):
        return px.record(self.g, base_dir=str(self.tmp / "home"), registry=str(self.tmp / "pb"), pack=str(PACK), state=str(self.tmp / "state"), out=str(self.tmp / "out"))

    def test_record_writes_fies_experiment_decision_lineage_checkpoint_and_dashboard(self):
        self.flow()
        out = self.rec()
        self.assertTrue(out["isolated"])
        self.assertEqual(out["verdict"], "provisional")  # one matched pair can never reach champion
        self.assertEqual(out["decision"]["action"], "confirm_on_fresh_scenarios")
        self.assertEqual(out["confidence"]["band"], "low")
        e = next(x for x in self.store.list_experiments(limit=10) if x["name"] == "principal-evolution/gen-x")
        self.assertEqual(e["dataset_id"], "factory-principal-derived-gen-x")
        self.assertEqual(e["gate"]["verdict"], "provisional")
        self.assertTrue(e["gate"]["independent_evaluation"])
        self.assertEqual(e["metrics"]["decision"]["action"], "confirm_on_fresh_scenarios")
        self.assertEqual(e["metrics"]["isolation"]["worker_saw_hidden_tests"], False)
        self.assertEqual(e["metrics"]["derived_scenarios"][0]["parent"], "S-software_engineering-08")
        ds = self.store.get_dataset("factory-principal-derived-gen-x", "1")
        row = json.loads(Path(ds["path"]).read_text().splitlines()[0])
        self.assertEqual(row["inputs"]["derived_from"]["id"], "S-software_engineering-08")
        j = pe.Journal(self.store, self.tmp / "state", "principal-evolution-campaign").load()
        self.assertEqual((j["role"], j["outcome"]), ("optimizer", "provisional"))
        self.assertIn("confirm_on_fresh_scenarios", j["next_step"])
        html = (self.tmp / "out" / "dashboard.html").read_text()
        for k in ("confirm_on_fresh_scenarios", "isolated evaluator", "Hypotheses, risks and rollback", "Derived scenarios", "D-software_engineering-08-h1"):
            self.assertIn(k, html)
        data = json.loads((self.tmp / "out" / "evolution.json").read_text())
        dom = {c["domain"]: c for c in data["coverage"]}
        self.assertTrue(dom["data_science"]["explore"]["allowed"])  # other domains can start without SE gates
        self.assertTrue(any("protocol-only" in b for b in dom["data_science"]["promotion_blockers"]))
        self.assertEqual(self.store.list_experiments(limit=10)[0]["status"], "evaluated")

    def test_same_session_record_is_labelled_non_independent_and_cannot_champion(self):
        self.flow(grade_host=px.runtime_fingerprint()["host_sha256"])
        out = self.rec()
        self.assertFalse(out["isolated"])
        self.assertIn("non_independent", out["decision"]["labels"])
        self.assertIn("evaluator not isolated: same-session judgment", out["confidence"]["reasons"])
        e = self.store.list_experiments(limit=1)[0]
        self.assertEqual(e["metrics"]["isolation"]["worker_saw_hidden_tests"], True)
        self.assertIn("same-session", (self.tmp / "out" / "dashboard.html").read_text())

    def test_disputed_generation_is_excluded_from_exported_evidence_and_promotion(self):
        from outer_loop.intelligence import principal_evidence_quality as eq
        disputed = {"status": "disputed", "eligible_for_confirmation": False, "blockers": ["material evidence defect: fixture"], "assessments": [], "note": "FIXTURE"}
        self.flow()
        with mock.patch.object(eq, "effective", return_value=disputed):
            out = self.rec()
        data = json.loads((self.tmp / "out" / "evolution.json").read_text())
        self.assertEqual(data["generations"][0]["evidence_quality"]["status"], "disputed")
        se = next(c for c in data["coverage"] if c["domain"] == "software_engineering")
        self.assertEqual(se["excluded_evidence_generations"], ["gen-x"])
        self.assertIn("latest experiment has a material evidence-quality defect", se["promotion_blockers"])
        self.assertEqual(out["verdict"], "provisional")  # the stored verdict is never rewritten
        self.assertEqual(self.store.list_experiments(limit=1)[0]["gate"]["verdict"], "provisional")

    def test_record_survives_a_failing_dashboard_refresh(self):
        # the throwaway fixture has no v0.3 playbooks next to it, so the bundle build must fail; the experiment record must not
        self.flow()
        with mock.patch.dict(os.environ, {"PRINCIPAL_DASHBOARD_PUBLISH_DIR": str(self.tmp / "pub")}):
            out = self.rec()
        self.assertEqual(out["dashboard_refresh"], "stale")
        self.assertEqual(out["verdict"], "provisional")
        self.assertEqual(self.store.list_experiments(limit=10)[0]["status"], "evaluated")
        self.assertFalse((self.tmp / "pub" / "current").exists())  # nothing half-published
        ev = self.store.list_events(event_type="principal_dashboard.refresh", limit=5)
        self.assertEqual(ev[0]["payload"]["state"], "stale")

    def test_recording_twice_and_registry_drift_refused(self):
        self.flow()
        self.rec()
        with self.assertRaises(FileExistsError):
            self.rec()

    def test_candidate_that_regresses_is_rejected_and_rolled_back(self):
        self.g = px.Gen(self.gd, self.repo)
        px.freeze(self.g, self.private)
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "freeze", t=1700000100)
        self.arms(baseline=GOOD, candidate=BUGGY)
        px.seal_arms(self.g)
        sh(self.repo, "add", "-A")
        sh(self.repo, "commit", "-qm", "arms", t=1700000200)
        fp = px.runtime_fingerprint()
        with mock.patch.object(px, "runtime_fingerprint", lambda: {**fp, "host_sha256": "other"}):
            px.grade(self.g, self.private)
        out = self.rec()
        self.assertEqual((out["verdict"], out["decision"]["action"]), ("rejected", "rollback_and_narrow"))
        e = self.store.list_experiments(limit=1)[0]
        self.assertEqual(e["status"], "rejected")
        self.assertTrue(e["metrics"]["regressions"][0]["critical"])
        pb = pe.Playbooks(self.store, self.tmp / "pb")
        self.assertEqual(pb.best("software_engineering"), pe.sha(BASE))  # rollback: the parent stays the comparator


class StaticScanScope(unittest.TestCase):
    def test_default_scans_tests_too_and_module_scope_does_not(self):
        with tempfile.TemporaryDirectory() as d:
            w = Path(d)
            (w / "mod.py").write_text("import json\n")
            (w / "test_own.py").write_text("import subprocess\n")
            self.assertFalse(px._static_clean(w))
            self.assertTrue(px._static_clean(w, {"mod.py"}))
            (w / "mod.py").write_text("import socket\n")
            self.assertFalse(px._static_clean(w, {"mod.py"}))  # the product module is still scanned


if __name__ == "__main__":
    unittest.main()
