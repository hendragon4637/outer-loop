"""principal_ux_generation: freeze verification, sealing, staging, recording. Synthetic generation in a temp dir; nothing here runs generated code.
Passing proves the machinery binds hashes, refuses tampering/double-recording and keeps UX evidence protocol-only; it says nothing about any playbook being better."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence import principal_ux_generation as ux
from outer_loop.intelligence.store import FIESStore

CAMP = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "campaigns"
PACK = CAMP / "progressive-180-v1"
_spec = importlib.util.spec_from_file_location("register_pack_ux", CAMP / "register_pack.py")
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)

SIDS = [f"S-ux_product_design-{n}" for n in ("03", "05", "07")]
BASE = "# UX playbook\n\nBe careful.\n"
CAND = BASE + "\n## Experimental addendum — state inventory\n\nInventory every state.\n"
CHECKS = ["G1", "G2", "S1"]


def sha(b: bytes) -> str:
    return ux.sha(b)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.g = self.tmp / "evo" / "gen-x"
        (self.g / "profiles").mkdir(parents=True)
        (self.g / "frozen" / "scenarios").mkdir(parents=True)
        (self.g / "profiles" / "baseline.md").write_text(BASE)
        (self.g / "profiles" / "candidate.md").write_text(CAND)
        (self.g / "frozen" / "OUTPUT_CONTRACT.md").write_text("contract\n")
        self.ev = self.tmp / "ux-eval.cjs"
        self.ev.write_text("// evaluator\n")
        scen = {}
        for sid in SIDS:
            spec = f"spec {sid}\n"
            (self.g / "frozen" / "scenarios" / f"{sid}.md").write_text(spec)
            scen[sid] = {"spec_sha256": sha(spec.encode()), "checks": CHECKS, "recovery_class_checks": ["S1"], "pack_scenario_sha256": "0" * 64}
        crit = {"schema": "principal-ux-protocol/2", "hypothesis": "h", "domain": "ux_product_design", "scenarios": scen,
                "evaluator": {"sha256": sha(self.ev.read_bytes())}, "output_contract_sha256": sha(b"contract\n")}
        (self.g / "frozen" / "criteria.json").write_text(json.dumps(crit, indent=1, sort_keys=True))
        fz = {"generation": "gen-x", "frozen_at": "2026-01-01T00:00:00+00:00", "criteria_sha256": sha((self.g / "frozen" / "criteria.json").read_bytes()),
              "evaluator_sha256": sha(self.ev.read_bytes()), "profile_sha256": {"baseline": sha(BASE.encode()), "candidate": sha(CAND.encode())}}
        (self.g / "FROZEN.json").write_text(json.dumps(fz))
        self.arms = self.tmp / "arms"
        for sid in SIDS:
            for arm in ("baseline", "candidate"):
                d = self.arms / sid / arm
                d.mkdir(parents=True)
                (d / "index.html").write_text(f"<html>{sid} {arm}</html>")
                (d / "README.md").write_text("notes")

    def seal(self, at="2026-01-02T00:00:00+00:00"):
        return ux.seal(self.g, self.arms, executor_surface="test-surface", sealed_at=at)

    def results(self, cand_extra=True):
        rows = []
        for sid in SIDS:
            rows.append({"scenario": sid, "arm": "baseline", "checks": {"G1": True, "G2": True, "S1": False}, "details": {}})
            rows.append({"scenario": sid, "arm": "candidate", "checks": {"G1": True, "G2": True, "S1": cand_extra}, "details": {}})
        return {"schema": "principal-ux-eval/2", "playwright": "x", "browser": "y", "results": rows}


class FreezeTest(Fixture):
    def test_verify_freeze_passes_untouched(self):
        self.assertEqual(ux.verify_freeze(self.g, self.ev)["criteria_sha256"], sha((self.g / "frozen" / "criteria.json").read_bytes()))

    def test_every_tamper_is_reported(self):
        for rel, text in (("frozen/criteria.json", "{}"), ("profiles/candidate.md", "x"), ("frozen/OUTPUT_CONTRACT.md", "x"), ("frozen/scenarios/" + SIDS[0] + ".md", "x")):
            p = self.g / rel
            old = p.read_text()
            p.write_text(text)
            with self.assertRaises(ValueError, msg=rel):
                ux.verify_freeze(self.g, self.ev)
            p.write_text(old)
        self.ev.write_text("// edited\n")
        with self.assertRaisesRegex(ValueError, "evaluator"):
            ux.verify_freeze(self.g, self.ev)

    def test_arms_sealed_before_freeze_are_refused(self):
        self.seal(at="2025-12-31T00:00:00+00:00")
        with self.assertRaisesRegex(ValueError, "before the freeze"):
            ux.verify_freeze(self.g, self.ev)


class PreflightTest(Fixture):
    def test_preflight_registers_a_clean_candidate(self):
        self.assertEqual(ux.preflight(self.g), {"baseline": sha(BASE.encode()), "candidate": sha(CAND.encode())})

    def test_preflight_refuses_a_candidate_the_lint_rejects(self):
        (self.g / "profiles" / "candidate.md").write_text(CAND + "\nThis addendum does not waive human review.\n")
        with self.assertRaisesRegex(ValueError, "addendum lint"):
            ux.preflight(self.g)


class SealTest(Fixture):
    def test_seal_hashes_every_file_flat_named_and_refuses_overwrite(self):
        arms = self.seal()
        self.assertIn("S03.baseline.index.html", arms["files"])
        self.assertIn("S07.candidate.README.md", arms["files"])
        self.assertEqual(len(arms["files"]), 12)
        for name, digest in arms["files"].items():
            self.assertEqual(sha((self.g / "arm-sources" / name).read_bytes()), digest)
        with self.assertRaises(FileExistsError):
            self.seal()

    def test_binary_screenshots_are_hashed_but_not_copied(self):
        (self.arms / SIDS[0] / "baseline" / "shot.png").write_bytes(b"\x89PNG\xff\xfe")
        arms = self.seal()
        self.assertEqual(arms["excluded_binary_sha256"]["S03.baseline.shot.png"], sha(b"\x89PNG\xff\xfe"))
        self.assertFalse((self.g / "arm-sources" / "S03.baseline.shot.png").exists())
        self.assertEqual(len(arms["files"]), 12)

    def test_missing_arm_symlink_and_credentials_are_refused_without_writing(self):
        (self.arms / SIDS[1] / "candidate" / "index.html").unlink()
        with self.assertRaisesRegex(ValueError, "missing arm"):
            self.seal()
        (self.arms / SIDS[1] / "candidate" / "index.html").write_text("ok")
        (self.arms / SIDS[0] / "baseline" / "link.md").symlink_to(self.ev)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.seal()
        (self.arms / SIDS[0] / "baseline" / "link.md").unlink()
        (self.arms / SIDS[2] / "baseline" / "README.md").write_text("token ghp_" + "a" * 30)
        with self.assertRaisesRegex(ValueError, "sensitive"):
            self.seal()
        self.assertFalse((self.g / "arm-sources").exists() or (self.g / "ARMS.json").exists())

    def test_stage_for_eval_rebuilds_pages_and_detects_changed_seal(self):
        self.seal()
        out = ux.stage_for_eval(self.g, self.tmp / "stage")
        self.assertEqual((out / SIDS[1] / "candidate" / "index.html").read_text(), f"<html>{SIDS[1]} candidate</html>")
        (self.g / "arm-sources" / "S03.baseline.index.html").write_text("changed")
        with self.assertRaisesRegex(ValueError, "sealed file changed"):
            ux.stage_for_eval(self.g, self.tmp / "stage2")


class RecordTest(Fixture):
    def setUp(self):
        super().setUp()
        self.store = FIESStore(self.tmp / "home")
        errors, recs, _, _ = rp.build()
        self.assertEqual(errors, [])
        self.store.publish_dataset(*pe.SCENARIO_DATASET, "test copy of the 180 pack", recs)
        self.seal()
        self.rpath = self.tmp / "objective-results.json"

    def rec(self, results=None, gens=0):
        self.rpath.write_text(json.dumps(results or self.results()))
        return ux.record(self.g, self.rpath, evaluator=self.ev, base_dir=str(self.tmp / "home"), registry=str(self.tmp / "pb"), generations_run=gens, pack=str(PACK),
                         executor_surface="exec", evaluator_surface="eval", test_author_surface="author")

    def test_ux_evidence_is_protocol_only_so_verdict_is_inconclusive_even_when_candidate_wins(self):
        out = self.rec()
        self.assertEqual(out["verdict"], "inconclusive")
        self.assertEqual(out["pairs"], 3)
        self.assertGreater(out["delta"], 0)
        e = next(x for x in self.store.list_experiments(limit=10) if x["name"] == "principal-evolution/gen-x")
        self.assertEqual(e["gate"]["verdict"], "inconclusive")
        self.assertFalse(e["metrics"]["isolation"]["verified"])
        self.assertEqual(e["metrics"]["raw_compare"]["verdict"], "rejected")  # compare() labels protocol-only evidence rejected; the raw verdict stays on record
        self.assertEqual(e["metrics"]["raw_compare"]["reject_reasons"], ["protocol_only"])
        for f in ("results.json", "decision.json", "fies.json"):
            self.assertTrue((self.g / f).is_file(), f)
        self.assertEqual(json.loads((self.g / "fies.json").read_text())["experiment_id"], out["experiment_id"])

    def test_second_record_is_refused_and_does_not_duplicate_the_experiment(self):
        self.rec()
        with self.assertRaises(FileExistsError):
            self.rec()
        self.assertEqual(sum(1 for x in self.store.list_experiments(limit=10) if x["name"] == "principal-evolution/gen-x"), 1)

    def test_campaign_generation_count_is_passed_to_the_decision_not_the_global_experiment_count(self):
        self.assertNotEqual(self.rec(gens=0)["decision"]["action"], "stop_budget")

    def test_record_refuses_tampered_freeze_before_writing_anything(self):
        (self.g / "profiles" / "candidate.md").write_text("changed")
        with self.assertRaises(ValueError):
            self.rec()
        self.assertEqual(self.store.list_experiments(limit=10), [])
        self.assertFalse((self.g / "results.json").exists())


if __name__ == "__main__":
    unittest.main()
