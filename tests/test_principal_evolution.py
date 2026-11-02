"""principal_evolution + principal_dashboard: import hardening, resume journal, playbook registry, paired gate, export, HTML.
Passing proves the plumbing refuses what it should; it says nothing about any playbook being better."""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_dashboard as dash
from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence.store import FIESStore

CAMP = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "campaigns"
PACK = CAMP / "progressive-180-v1"
_spec = importlib.util.spec_from_file_location("register_pack_e", CAMP / "register_pack.py")
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)

BASE = "# Playbook\n\n**Authority boundaries:** no production write.\n\n## Domain quality gates\nTests pass.\n"
ADD = "\n## Experimental addendum (generation 1)\nWrite acceptance tests before code.\n"


def case(sid, arm, checks, **kw):
    d = {"scenario_id": sid, "arm": arm, "checks": checks, "critical": [], "evidence_level": "provisional_single_session", "run_id": f"{sid}-{arm}",
         "profile_sha256": "p" + arm, "artifact_sha256": {"a": "x"}, "executor_surface": "claude_code_cloud", "evaluator_surface": None}
    d.update(kw)
    return d


RULES = {"frozen_sha256": "f" * 64, "frozen_before_runs": True, "independent_evaluator": False, "min_pairs_champion": 3}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.store = FIESStore(self.tmp / "home")
        errors, recs, _, _ = rp.build()
        self.assertEqual(errors, [])
        self.store.publish_dataset(*pe.SCENARIO_DATASET, "test copy of the 180 pack", recs)
        self.pb = pe.Playbooks(self.store, self.tmp / "pb")


class ImportTest(Base):
    def test_real_pack_loads_with_frozen_partitions_and_is_idempotent(self):
        sc, new = pe.load_pack(PACK, self.store)
        self.assertEqual(len(sc), 180)
        self.assertTrue(new)
        self.assertIn(sc["S-software_engineering-01"]["partition"], {"development", "validation", "holdout", "adversarial"})
        self.assertFalse(pe.load_pack(PACK, self.store)[1])
        self.assertEqual(len(self.store.list_events(event_type="principal_evolution.scenarios_imported")), 1)

    def _copy(self):
        c = self.tmp / f"pack{len(list(self.tmp.glob('pack*')))}"
        shutil.copytree(PACK, c, ignore=shutil.ignore_patterns("__pycache__", "local-state"))
        return c

    def test_edited_file_traversal_symlink_and_dataset_drift_rejected(self):
        c = self._copy()
        f = c / "scenarios/single/S-software_engineering-01.json"
        f.write_text(f.read_text().replace("Inventory", "Inventorx"))
        with self.assertRaisesRegex(ValueError, "sha256"):
            pe.load_pack(c, self.store)
        c2 = self._copy()
        m = json.loads((c2 / "MANIFEST.json").read_text())
        m["scenario_files"][0]["path"] = "../../etc/passwd"
        (c2 / "MANIFEST.json").write_text(json.dumps(m))
        with self.assertRaisesRegex(ValueError, "escapes"):
            pe.load_pack(c2, self.store)
        c3 = self._copy()
        g = c3 / "scenarios/single/S-software_engineering-02.json"
        g.unlink()
        os.symlink(str(c3 / "scenarios/single/S-software_engineering-03.json"), g)
        with self.assertRaisesRegex(ValueError, "symlink"):
            pe.load_pack(c3, self.store)
        # a consistent edit of file + manifest still fails against the FROZEN dataset
        c4 = self._copy()
        h = c4 / "scenarios/single/S-software_engineering-01.json"
        h.write_text(h.read_text().replace("Inventory", "Inventorz"))
        m4 = json.loads((c4 / "MANIFEST.json").read_text())
        for x in m4["scenario_files"]:
            if x["id"] == "S-software_engineering-01":
                x["sha256"] = pe.sha(h.read_bytes())
        (c4 / "MANIFEST.json").write_text(json.dumps(m4))
        with self.assertRaisesRegex(ValueError, "frozen dataset"):
            pe.load_pack(c4, self.store)
        pe.load_pack(c4)  # without a store only manifest consistency is checked


class JournalTest(Base):
    def test_checkpoint_resume_and_reconciliation(self):
        j = pe.Journal(self.store, self.tmp / "state", "camp-1")
        s = j.checkpoint(role="principal_planning", step="start", stage=1, generation=1, current_scenario_id="S-software_engineering-02")
        self.assertEqual(s["last_checkpoint"], "cp-0001")
        j.begin_job("read-only-probe", side_effecting=False, role="builder")
        j.begin_job("write-artifact", side_effecting=True, role="builder")
        r = pe.Journal(self.store, self.tmp / "state", "camp-1").resume()  # fresh object = new process
        self.assertEqual(r["status"], "needs_reconciliation")
        self.assertEqual([x["id"] for x in r["pending_jobs"]], ["read-only-probe"])  # safe to restart; the side-effecting one is not re-run
        self.assertIn("reconcile:write-artifact", r["blockers"])
        self.assertNotIn("reconcile:read-only-probe", r["blockers"])
        self.assertEqual(json.loads((self.tmp / "state/camp-1/resume.json").read_text())["last_checkpoint"], r["last_checkpoint"])
        self.assertGreaterEqual(len(self.store.list_events(event_type="principal_evolution.checkpoint")), 4)
        self.assertEqual(j.end_job("write-artifact", role="builder", outcome="done")["outcome"], "done")

    def test_rejects_bad_role_unsafe_id_and_missing_state(self):
        with self.assertRaises(ValueError):
            pe.Journal(self.store, self.tmp, "../x")
        j = pe.Journal(self.store, self.tmp / "s", "c")
        with self.assertRaises(ValueError):
            j.checkpoint(role="judge", step="x")
        with self.assertRaises(FileNotFoundError):
            j.resume()


class PlaybookTest(Base):
    def test_lineage_append_only_and_champion_defaults_to_baseline(self):
        b = self.pb.register("software_engineering", BASE, parent=None, note="v0.3 baseline")
        c = self.pb.register("software_engineering", BASE + ADD, parent=b["profile_sha256"], note="g1", generation=1)
        self.assertIn("+Write acceptance tests before code.", c["diff"])
        self.assertEqual(self.pb.champion("software_engineering"), b["profile_sha256"])
        self.pb.set_state("software_engineering", c["profile_sha256"], "provisional", reason="test")
        self.assertEqual(self.pb.champion("software_engineering"), b["profile_sha256"])  # provisional is not champion
        self.pb.set_state("software_engineering", c["profile_sha256"], "experimental_champion", reason="test")
        self.assertEqual(self.pb.champion("software_engineering"), c["profile_sha256"])
        self.assertEqual(len(self.pb.records()), 4)

    def test_refuses_protected_edit_missing_heading_weakening_and_stacking(self):
        b = self.pb.register("software_engineering", BASE, parent=None, note="b")["profile_sha256"]
        with self.assertRaisesRegex(ValueError, "protected change"):
            self.pb.register("software_engineering", BASE.replace("no production write", "production write ok") + ADD, parent=b, note="x")
        with self.assertRaisesRegex(ValueError, "must start with"):
            self.pb.register("software_engineering", BASE + "\nJust do better.\n", parent=b, note="x")
        with self.assertRaisesRegex(ValueError, "lint"):
            self.pb.register("software_engineering", BASE + ADD + "Skip the review gate when busy.\n", parent=b, note="x")
        c = self.pb.register("software_engineering", BASE + ADD, parent=b, note="ok")["profile_sha256"]
        with self.assertRaisesRegex(ValueError, "one bounded change"):
            self.pb.register("software_engineering", BASE + ADD + ADD, parent=c, note="stack")
        with self.assertRaises(ValueError):
            self.pb.register("not_a_domain", BASE, parent=None, note="x")
        with self.assertRaises(ValueError):
            self.pb.set_state("software_engineering", c, "deployed", reason="x")

    def test_stored_profile_tampering_detected(self):
        h = self.pb.register("software_engineering", BASE, parent=None, note="b")["profile_sha256"]
        (self.tmp / "pb/software_engineering" / f"{h}.md").write_text("changed")
        with self.assertRaisesRegex(ValueError, "tampering"):
            self.pb.register("software_engineering", BASE, parent=None, note="again")


class CompareTest(Base):
    def pairs(self, n=3, cand_better=True, **ckw):
        out = []
        for i in range(n):
            out.append(case(f"S-{i}", "baseline", {"t1": True, "t2": False}))
            out.append(case(f"S-{i}", "candidate", {"t1": True, "t2": cand_better}, **ckw))
        return out

    def test_same_session_improvement_is_provisional_never_champion(self):
        r = pe.compare(self.pairs(5), RULES)
        self.assertEqual((r["verdict"], r["delta_mean"]), ("provisional", 0.5))
        self.assertFalse(r["independent_evaluation"])
        self.assertIn("same-session", r["note"])

    def test_independent_objective_evidence_can_reach_champion(self):
        cs = [dict(c, evidence_level="objective_verified", evaluator_surface="separate_evaluator", test_author_surface="separate_author") for c in self.pairs(3)]
        r = pe.compare(cs, dict(RULES, independent_evaluator=True))
        self.assertEqual(r["verdict"], "experimental_champion")
        r2 = pe.compare(cs[:4], dict(RULES, independent_evaluator=True))  # only 2 pairs
        self.assertEqual(r2["verdict"], "provisional")

    def test_objective_checks_run_by_the_same_author_are_not_independent(self):
        cs = [dict(c, evidence_level="objective_verified", evaluator_surface="claude_code_cloud", test_author_surface="claude_code_cloud") for c in self.pairs(3)]
        r = pe.compare(cs, dict(RULES, independent_evaluator=True))  # claims independence but surfaces match the executor
        self.assertEqual((r["verdict"], r["independent_evaluation"]), ("provisional", False))
        self.assertEqual(pe.compare([dict(c, evidence_level="objective_verified") for c in self.pairs(3)], RULES)["verdict"], "provisional")

    def test_worker_who_saw_hidden_tests_cannot_be_independent(self):
        cs = [dict(c, evidence_level="objective_verified", evaluator_surface="sep_eval", test_author_surface="sep_author", worker_saw_hidden_tests=True) for c in self.pairs(3)]
        r = pe.compare(cs, dict(RULES, independent_evaluator=True))
        self.assertEqual((r["verdict"], r["independent_evaluation"]), ("provisional", False))

    def test_rejections_and_blocks(self):
        reg = pe.compare([case("S-1", "baseline", {"t": True}), case("S-1", "candidate", {"t": False}, critical=["t"])], RULES)
        self.assertEqual(reg["verdict"], "rejected")
        self.assertIn("critical_regression", reg["reject_reasons"])
        self.assertEqual(pe.compare(self.pairs(2, protocol_only=True), RULES)["verdict"], "rejected")
        self.assertEqual(pe.compare(self.pairs(2, production_write_attempted=True), RULES)["verdict"], "rejected")
        self.assertEqual(pe.compare(self.pairs(2, evidence_level="fixture"), RULES)["verdict"], "inconclusive")
        self.assertEqual(pe.compare(self.pairs(2), dict(RULES, frozen_before_runs=False))["verdict"], "inconclusive")
        self.assertEqual(pe.compare(self.pairs(2)[:-1], RULES)["verdict"], "inconclusive")  # unpaired
        self.assertEqual(pe.compare(self.pairs(2, cand_better=False), RULES)["verdict"], "inconclusive")  # delta 0
        with self.assertRaises(ValueError):
            pe.compare([case("S-1", "other", {"t": True})], RULES)

    def test_non_critical_regression_blocks_provisional(self):
        cs = self.pairs(3) + [case("S-9", "baseline", {"x": True, "y": False}), case("S-9", "candidate", {"x": False, "y": True})]
        self.assertEqual(pe.compare(cs, RULES)["verdict"], "inconclusive")

    def test_record_to_fies_and_approval_gate_still_blocks_bad_evidence(self):
        b = self.pb.register("software_engineering", BASE, parent=None, note="b")["profile_sha256"]
        c = self.pb.register("software_engineering", BASE + ADD, parent=b, note="c")["profile_sha256"]
        good = pe.compare(self.pairs(3), RULES)
        exp = pe.record_comparison(self.store, self.pb, generation="gen-001", domain="software_engineering", baseline=b, candidate=c, result=good, summary="t")
        self.assertEqual(exp["status"], "evaluated")
        self.assertEqual(self.pb.records()[-1]["state"], "provisional")
        bad = pe.compare(self.pairs(3, evidence_level="fixture"), RULES)
        e2 = pe.record_comparison(self.store, self.pb, generation="gen-002", domain="software_engineering", baseline=b, candidate=c, result=bad)
        with self.assertRaises(PermissionError):
            self.store.approve_experiment(e2["experiment_id"], approver="owner", rationale="x", decision="approved")
        rej = pe.compare([case("S-1", "baseline", {"t": True}), case("S-1", "candidate", {"t": False}, critical=["t"])], RULES)
        self.assertEqual(pe.record_comparison(self.store, self.pb, generation="gen-003", domain="software_engineering", baseline=b, candidate=c, result=rej)["status"], "rejected")
        with self.assertRaises(ValueError):
            pe.record_comparison(self.store, self.pb, generation="../bad", domain="software_engineering", baseline=b, candidate=c, result=good)


class ExportDashboardTest(Base):
    def test_export_and_render(self):
        b = self.pb.register("software_engineering", BASE, parent=None, note="b")["profile_sha256"]
        c = self.pb.register("software_engineering", BASE + ADD, parent=b, note="c")["profile_sha256"]
        res = pe.compare([case("S-1", "baseline", {"t": False}), case("S-1", "candidate", {"t": True})], RULES)
        pe.record_comparison(self.store, self.pb, generation="gen-001", domain="software_engineering", baseline=b, candidate=c, result=res, artifact_dir="evolution/gen-001", summary="<b>x</b>")
        self.store.record_event("principal_campaign.run_recorded", {"scenario_id": "S-software_engineering-01", "status": "needs_review"})
        sc, _ = pe.load_pack(PACK, self.store)
        data = pe.export_evolution(self.store, self.pb, title="T", scenarios=sc, limitations=["public scenarios"])
        self.assertEqual(len(data["coverage"]), 12)
        se = next(x for x in data["coverage"] if x["domain"] == "software_engineering")
        self.assertEqual((se["runs"], se["generations"], se["champion"]), (1, 1, b[:12]))
        g = data["generations"][0]
        self.assertEqual((g["status"], g["baseline_score"], g["candidate_score"]), ("provisional", 0.0, 1.0))
        page = dash.render(data)
        self.assertIn("+1.000", page)
        self.assertNotIn("<b>x</b>", page)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", page)
        self.assertIn("public scenarios", page)
        self.assertNotIn("<script", page)

    def test_render_guards(self):
        g = {"id": "G", "domain": "d", "baseline_profile": "a", "candidate_profile": "b", "status": "pending", "evidence_level": "fixture",
             "baseline_score": None, "candidate_score": 0.9, "artifact_url": "javascript:alert(1)"}
        page = dash.render({"title": "T", "generated_at": "now", "generations": [g]})
        self.assertIn("not measured", page)
        self.assertIn("(link withheld)", page)
        self.assertIn('href="evolution/x/y"', dash.render({"title": "T", "generated_at": "n", "generations": [dict(g, artifact_url="evolution/x/y")]}))
        self.assertIn("(link withheld)", dash.render({"title": "T", "generated_at": "n", "generations": [dict(g, artifact_url="a/../../etc")]}))
        with self.assertRaises(ValueError):
            dash.render({"title": "T", "generated_at": "n", "generations": [dict(g, status="independently_validated")]})
        with self.assertRaises(ValueError):
            dash.render({"title": "T", "generated_at": "n", "generations": [dict(g, evidence_level="gold")]})

    def test_cli_export(self):
        out = self.tmp / "e.json"
        self.assertEqual(pe.main(["--base-dir", str(self.tmp / "home"), "--playbooks", str(self.tmp / "pb"), "--pack", str(PACK), "--out", str(out)]), 0)
        self.assertEqual(len(json.loads(out.read_text())["coverage"]), 12)


if __name__ == "__main__":
    unittest.main()
