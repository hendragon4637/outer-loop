"""principal_program: research program controller. Passing proves the controller routes, refuses and recovers as specified.
It says nothing about any playbook being better. Fixture assessments and fixture authorizations below are labelled FIXTURE and are not findings."""
import copy
import hashlib
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_continuation as pc
from outer_loop.intelligence import principal_dashboard_publish as dpub
from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence import principal_program as pp
from outer_loop.intelligence import principal_program_evidence as ev
from outer_loop.intelligence.store import FIESStore

REAL = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "evolution"
PROFILES = REAL.parent
PROD = PROFILES / "v0.3"
GENS = ["gen-002", "gen-003", "gen-004", "gen-005"]


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + p.read_bytes())
    return h.hexdigest()


def fixture_assessment(evidence: Path, gen: str, status: str, *, aid=None, supersedes=None, family="gpt", counts=None) -> dict:
    """FIXTURE: a well-formed contract-v1 record. Not a finding about the real generation."""
    rec = {"schema": ev.SCHEMA, "assessment_id": aid or f"eq-{gen}-0001", "generation": gen, "experiment_id": None, "assessed_at": "2026-11-03T10:00:00Z",
           "assessor": {"name": "FIXTURE", "role": "reviewer", "model_family": family, "session": "test"},
           "subject": {"decision_sha256": "x", "frozen_verdict": "provisional", "frozen_action": "stop_budget", "frozen_delta": 0.0333},
           "status": status, "counts_as_improvement": status == "valid" if counts is None else counts,
           "effective": {"verdict": "inconclusive", "delta": 0.0}, "findings": [{"id": "f1", "description": "FIXTURE finding"}], "supersedes": supersedes}
    rec["sha256"] = ev._digest(rec)
    d = evidence / gen
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{rec['assessment_id']}.json").write_text(json.dumps(rec), encoding="utf-8")
    return rec


def auth(c: pp.Controller, cid: str, **over) -> dict:
    camp = c.state()["campaigns"][cid]
    a = {"kind": "fixture", "authorized_by": "fixture-human", "charter_sha256": camp["charter_sha256"], "governance_sha256": pc.GOVERNANCE_SHA,
         "scope": pp.SCOPE, "budget_generations": camp["budget"], "granted_at": "2026-11-03T10:00:00Z", "expires_at": None}
    return {**a, **over}


def fake_decision(path: Path, gen: str, verdict="inconclusive", action="replicate_on_fresh_scenarios") -> Path:
    """FIXTURE decision.json in the real shape."""
    sig = copy.deepcopy(json.loads((REAL / "gen-003" / "decision.json").read_text())["signals"])
    sig["verdict"], sig["ceiling"] = verdict, False
    path.write_text(json.dumps({"generation": gen, "experiment_id": None, "signals": sig, "decision": {"action": action, "mode": "x", "params": {}}}), encoding="utf-8")
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.evidence = self.tmp / "evidence"
        self.c = pp.Controller(self.tmp / "state", REAL, self.evidence, mode="simulation", identity={"runtime": "test"})
        self.c.import_campaign("camp-001", "software_engineering", GENS)


class Completion(Base):
    def test_real_campaign_imports_as_successful_stop_budget(self):
        c = self.c.state()["campaigns"]["camp-001"]
        self.assertEqual((c["status"], c["end_reason"], c["generations_run"], c["budget"]), ("completed", "stop_budget", 4, 4))
        self.assertEqual([g["verdict"] for g in c["generations"]], ["provisional", "inconclusive", "rejected", "provisional"])
        self.assertEqual(c["generations"][0]["decision_sha256"], hashlib.sha256((REAL / "gen-002" / "decision.json").read_bytes()).hexdigest())

    def test_incomplete_campaign_is_not_imported(self):
        with self.assertRaises(ValueError):
            self.c.import_campaign("camp-x", "software_engineering", ["gen-002"])

    def test_import_is_idempotent_and_records_are_untouched(self):
        before = tree_hash(REAL)
        n = self.c.state()["seq"]
        self.c.import_campaign("camp-001", "software_engineering", GENS)
        self.assertEqual(self.c.state()["seq"], n)
        self.c.tick()
        self.assertEqual(tree_hash(REAL), before)  # generation records are read, never written

    def test_state_dir_must_be_separate_from_records(self):
        with self.assertRaises(ValueError):
            pp.Controller(REAL / "program-state", REAL)

    def test_completed_campaign_cannot_be_resumed_or_extended(self):
        d = fake_decision(self.tmp / "d.json", "gen-006")
        with self.assertRaises(pp.BudgetSpent):
            self.c.record_generation("camp-001", d)
        self.assertEqual(self.c.state()["campaigns"]["camp-001"]["generations_run"], 4)


class Lanes(Base):
    def test_se_lane_held_until_assessed_and_other_domains_are_not_blocked(self):
        out = self.c.tick()
        acts = {(a["action"], a["domain"]) for a in out["actions"]}
        self.assertIn(("hold_lane", "software_engineering"), acts)
        for d in (d for d in pe.DOMAINS if d != "software_engineering"):
            self.assertIn(("plan_campaign", d), acts)
        S = self.c.state()
        self.assertEqual(S["held"]["software_engineering"]["generations"], ["gen-002", "gen-005"])
        self.assertTrue(all(c["objective"] == "baseline_exploration" and c["status"] == "awaiting_authorization" for k, c in S["campaigns"].items() if k != "camp-001"))

    def test_tick_is_idempotent(self):
        self.c.tick()
        n = self.c.state()["seq"]
        self.assertEqual(self.c.tick()["actions"], [])
        self.assertEqual(self.c.state()["seq"], n)

    def test_invalidated_evidence_puts_evaluator_repair_first(self):
        fixture_assessment(self.evidence, "gen-005", "invalidated")
        fixture_assessment(self.evidence, "gen-002", "valid", aid="eq-gen-002-0001")
        self.c.tick()
        S = self.c.state()
        rep = [c for c in S["campaigns"].values() if c["domain"] == "software_engineering" and c["objective"] == "evaluator_repair"]
        self.assertEqual(len(rep), 1)
        self.assertEqual(rep[0]["charter"]["addresses"], ["gen-005"])
        self.assertTrue(any("hidden test" in r for r in rep[0]["charter"]["requirements"]))
        self.assertNotIn("software_engineering", S["held"])
        self.assertEqual(rep[0]["status"], "awaiting_authorization")

    def test_valid_assessments_allow_an_improvement_objective_from_effective_evidence(self):
        fixture_assessment(self.evidence, "gen-005", "valid", family="human")
        fixture_assessment(self.evidence, "gen-002", "valid", family="human")
        self.c.tick()
        imp = [c for c in self.c.state()["campaigns"].values() if c["domain"] == "software_engineering" and c["objective"] == "improve_playbook" and c["status"] != "completed"]
        self.assertEqual(len(imp), 1)
        self.assertIn(imp[0]["charter"]["hypothesis"]["action"], pc.GOVERNANCE["auto_actions"])

    def test_after_repair_completes_lane_moves_to_improvement_on_effective_evidence(self):
        fixture_assessment(self.evidence, "gen-005", "invalidated")
        fixture_assessment(self.evidence, "gen-002", "valid", aid="eq-gen-002-0001")
        self.c.tick()
        cid = next(k for k, c in self.c.state()["campaigns"].items() if c["objective"] == "evaluator_repair")
        self.c.authorize(cid, auth(self.c, cid))
        self.c.start_campaign(cid)
        self.c.record_generation(cid, fake_decision(self.tmp / "g6.json", "gen-006", "inconclusive", "stop_budget"))
        self.assertEqual(self.c.state()["campaigns"][cid]["status"], "completed")
        self.c.tick()
        S = self.c.state()
        nxt = [c for c in S["campaigns"].values() if c["domain"] == "software_engineering" and c["status"] == "awaiting_authorization"]
        self.assertEqual([c["objective"] for c in nxt], ["improve_playbook"])
        self.assertEqual(nxt[0]["charter"]["hypothesis"]["action"], "replicate_on_fresh_scenarios")  # gen-005 read as inconclusive, not as a gain
        self.assertEqual(nxt[0]["predecessor"], cid)

    def test_degraded_evidence_also_triggers_repair(self):
        fixture_assessment(self.evidence, "gen-005", "degraded")
        fixture_assessment(self.evidence, "gen-002", "valid", aid="eq-gen-002-0001")
        self.c.tick()
        self.assertTrue(any(c["objective"] == "evaluator_repair" for c in self.c.state()["campaigns"].values()))


class Evidence(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_missing_directory_is_unassessed_not_an_error(self):
        self.assertEqual(ev.effective(None, "gen-005")["status"], "unassessed")
        self.assertEqual(ev.effective(self.tmp / "nope", "gen-005")["status"], "unassessed")

    def test_only_valid_assessment_counts_as_improvement(self):
        fixture_assessment(self.tmp, "gen-005", "invalidated")
        v = ev.effective(self.tmp, "gen-005")
        self.assertEqual((v["status"], v["counts_as_improvement"]), ("invalidated", False))
        self.assertFalse(ev.counts_as_improvement(v, "provisional"))
        self.assertTrue(ev.materially_defective(v, "provisional"))
        self.assertFalse(ev.materially_defective(v, "inconclusive"))
        fixture_assessment(self.tmp, "gen-002", "valid")
        ok = ev.effective(self.tmp, "gen-002")
        self.assertTrue(ev.counts_as_improvement(ok, "provisional"))
        self.assertFalse(ev.counts_as_improvement(ok, "rejected"))

    def test_bad_records_are_unreadable_and_count_for_nothing(self):
        r = fixture_assessment(self.tmp, "gen-005", "valid")
        p = self.tmp / "gen-005" / f"{r['assessment_id']}.json"
        for mutate in (lambda d: d.update(status="invalidated"),  # hash no longer matches
                       lambda d: d.update(schema="principal-evidence-quality/2"),
                       lambda d: d.update(generation="gen-004")):
            d = copy.deepcopy(r)
            mutate(d)
            p.write_text(json.dumps(d), encoding="utf-8")
            v = ev.effective(self.tmp, "gen-005")
            self.assertEqual((v["status"], v["counts_as_improvement"]), ("unreadable", False))
            self.assertTrue(ev.needs_assessment(v, "provisional"))
        p.write_text("{not json", encoding="utf-8")
        self.assertEqual(ev.effective(self.tmp, "gen-005")["status"], "unreadable")

    def test_non_valid_with_counts_true_is_unreadable(self):
        fixture_assessment(self.tmp, "gen-005", "invalidated", counts=True)
        self.assertEqual(ev.effective(self.tmp, "gen-005")["status"], "unreadable")

    def test_supersession_and_conflict(self):
        a = fixture_assessment(self.tmp, "gen-005", "invalidated", aid="eq-gen-005-0001")
        fixture_assessment(self.tmp, "gen-005", "valid", aid="eq-gen-005-0002", supersedes=a["assessment_id"])
        self.assertEqual(ev.effective(self.tmp, "gen-005")["assessment_id"], "eq-gen-005-0002")
        fixture_assessment(self.tmp, "gen-005", "degraded", aid="eq-gen-005-0003")  # second unsuperseded record
        self.assertEqual(ev.effective(self.tmp, "gen-005")["status"], "unreadable")

    def test_effective_signals_never_edit_the_frozen_signals(self):
        sig = json.loads((REAL / "gen-005" / "decision.json").read_text())["signals"]
        before = copy.deepcopy(sig)
        fixture_assessment(self.tmp, "gen-005", "invalidated")
        eff = ev.effective_signals(sig, ev.effective(self.tmp, "gen-005"))
        self.assertEqual(sig, before)
        self.assertEqual((eff["verdict"], eff["delta"], eff["independent"]), ("inconclusive", 0.0, False))
        self.assertEqual(sig["verdict"], "provisional")


class Authorization(Base):
    def setUp(self):
        super().setUp()
        self.c.tick()
        self.cid = "camp-002"

    def bad(self, **over):
        with self.assertRaises(PermissionError):
            self.c.authorize(self.cid, auth(self.c, self.cid, **over))

    def test_controller_cannot_authorize_itself_or_exceed_limits(self):
        self.bad(authorized_by="claude")
        self.bad(charter_sha256="0" * 64)
        self.bad(governance_sha256="0" * 64)
        self.bad(budget_generations=5)
        self.bad(budget_generations=0)
        self.bad(scope="production")
        self.bad(kind="auto")
        self.bad(expires_at="2020-01-01T00:00:00Z")
        self.assertEqual(self.c.state()["campaigns"][self.cid]["status"], "awaiting_authorization")

    def test_fixture_authorization_is_refused_outside_simulation(self):
        real = pp.Controller(self.tmp / "state", REAL, self.evidence, mode="real")
        with self.assertRaises(PermissionError):
            real.authorize(self.cid, auth(real, self.cid))
        real.authorize(self.cid, auth(real, self.cid, kind="human", authorized_by="hendra"))
        self.assertEqual(real.state()["campaigns"][self.cid]["authorization"]["label"], "human")

    def test_charter_budget_cannot_exceed_governance(self):
        with self.assertRaises(ValueError):
            pp.make_charter("data_science", "baseline_exploration", budget=5, basis=[], predecessor=None)
        for n in pp.DEFAULT_BUDGET.values():
            self.assertLessEqual(n, pc.GOVERNANCE["budget"]["max_generations_per_run"])

    def test_campaign_cannot_start_before_authorization(self):
        with self.assertRaises(ValueError):
            self.c.start_campaign(self.cid)

    def test_authorized_budget_is_enforced_generation_by_generation(self):
        self.c.authorize(self.cid, auth(self.c, self.cid, budget_generations=1))
        self.c.start_campaign(self.cid)
        self.assertTrue(self.c.can_run_generation(self.cid))
        self.c.record_generation(self.cid, fake_decision(self.tmp / "a.json", "gen-006"))
        c = self.c.state()["campaigns"][self.cid]
        self.assertEqual((c["status"], c["end_reason"]), ("completed", "stop_budget"))
        self.assertFalse(self.c.can_run_generation(self.cid))
        with self.assertRaises(pp.BudgetSpent):
            self.c.record_generation(self.cid, fake_decision(self.tmp / "b.json", "gen-007"))


class Recovery(Base):
    def running(self, cid="camp-002"):
        self.c.tick()
        self.c.authorize(cid, auth(self.c, cid))
        self.c.start_campaign(cid)
        return cid

    def test_interrupted_side_effecting_job_blocks_only_its_campaign(self):
        a = self.running("camp-002")
        b = self.running("camp-003")
        self.c.begin_job(a, "freeze-gen-006", side_effecting=True)
        c2 = pp.Controller(self.tmp / "state", REAL, self.evidence, mode="simulation")  # a restart: new object, same ledger
        c2.recover()
        S = c2.state()["campaigns"]
        self.assertEqual(S[a]["status"], "needs_reconciliation")
        self.assertIn("reconcile:freeze-gen-006", S[a]["blockers"])
        self.assertEqual(S[b]["status"], "running")  # another domain is not blocked
        self.assertTrue(c2.can_run_generation(b))
        self.assertFalse(c2.can_run_generation(a))
        n = c2.state()["seq"]
        c2.recover()
        self.assertEqual(c2.state()["seq"], n)  # recovery is idempotent: the job is not re-flagged
        with self.assertRaises(PermissionError):
            c2.reconcile(a, "freeze-gen-006", "completed", by="claude")
        c2.reconcile(a, "freeze-gen-006", "not_started", by="auditor")
        self.assertEqual(c2.state()["campaigns"][a]["status"], "running")

    def test_plain_job_is_requeued_once_then_quarantined(self):
        a = self.running()
        self.c.begin_job(a, "grade-d01", side_effecting=False)
        self.c.recover()
        self.assertEqual(self.c.state()["campaigns"][a]["jobs"]["grade-d01"]["retries"], 1)
        self.c.recover()  # requeued job has not been started again: still waiting, not quarantined
        self.assertIn("grade-d01", self.c.state()["campaigns"][a]["jobs"])
        self.c.begin_job(a, "grade-d01", side_effecting=False)  # started again, crashed again
        self.c.recover()
        self.assertNotIn("grade-d01", self.c.state()["campaigns"][a]["jobs"])
        self.assertEqual(self.c.state()["campaigns"][a]["status"], "running")

    def test_ended_job_needs_no_recovery(self):
        a = self.running()
        self.c.begin_job(a, "j", side_effecting=True)
        self.c.end_job(a, "j", "ok")
        self.assertEqual(self.c.recover(), [])

    def test_worker_unavailable_defers_only_this_lane(self):
        a = self.running("camp-002")
        self.c.authorize("camp-003", auth(self.c, "camp-003"))
        self.c.start_campaign("camp-003", worker_status="unavailable")
        S = self.c.state()["campaigns"]
        self.assertEqual((S["camp-003"]["status"], S["camp-003"]["blockers"]), ("authorized", ["paused_worker_unavailable"]))
        self.assertEqual(S[a]["status"], "running")

    def test_worker_switch_is_recorded(self):
        self.c.tick()
        self.c.authorize("camp-002", auth(self.c, "camp-002"))
        self.c.start_campaign("camp-002", worker_status="unavailable", fallback_workers=[{"name": "opencode", "available": True}])
        self.assertEqual(self.c.state()["campaigns"]["camp-002"]["worker"], "opencode")


class LedgerIntegrity(Base):
    def test_state_is_a_pure_replay_of_the_ledger(self):
        self.c.tick()
        again = pp.Controller(self.tmp / "state", REAL, self.evidence, mode="simulation")
        self.assertEqual(json.dumps(again.state(), sort_keys=True), json.dumps(self.c.state(), sort_keys=True))
        self.assertEqual(pp.replay(self.c.ledger.entries())["head"], self.c.ledger.entries()[-1]["sha256"])

    def test_tampering_stops_the_controller(self):
        self.c.tick()
        p = self.c.ledger.path
        p.write_text(p.read_text().replace("camp-002", "camp-999", 1), encoding="utf-8")
        with self.assertRaises(pp.LedgerCorrupt):
            self.c.state()
        with self.assertRaises(pp.LedgerCorrupt):
            self.c.tick()

    def test_deleted_middle_entry_is_detected(self):
        self.c.tick()
        lines = self.c.ledger.path.read_text().splitlines(True)
        del lines[1]
        self.c.ledger.path.write_text("".join(lines), encoding="utf-8")
        with self.assertRaises(pp.LedgerCorrupt):
            self.c.state()

    def test_torn_tail_is_ignored_then_discarded_on_next_append(self):
        self.c.tick()
        n = self.c.state()["seq"]
        with open(self.c.ledger.path, "ab") as f:
            f.write(b'{"seq": 99, "kind": "campaign_pla')  # crash in the middle of a write
        self.assertEqual(self.c.state()["seq"], n)
        self.c.attempt("deploy", "after crash")
        self.assertEqual(self.c.state()["seq"], n + 1)
        self.c.ledger.entries()  # chain still verifies

    def test_concurrent_appends_keep_the_chain(self):
        def go(i):
            for j in range(5):
                self.c.ledger.append("human_gate", {"gate": f"t{i}-{j}", "reason": "x"})
        ts = [threading.Thread(target=go, args=(i,)) for i in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        es = self.c.ledger.entries()
        self.assertEqual([e["seq"] for e in es], list(range(1, len(es) + 1)))

    def test_every_transition_reaches_fies(self):
        store = FIESStore(self.tmp / "home")
        c = pp.Controller(self.tmp / "state2", REAL, self.evidence, store=store, mode="simulation")
        c.import_campaign("camp-001", "software_engineering", GENS)
        c.tick()
        got = store.list_events(event_type="principal_program.transition", limit=500)
        self.assertEqual(len(got), c.state()["seq"])


class Boundaries(Base):
    def test_human_only_actions_are_recorded_never_performed(self):
        prod, gov = tree_hash(PROD), pc.GOVERNANCE_SHA
        for a in pc.GOVERNANCE["human_only"]:
            r = self.c.attempt(a)
            self.assertFalse(r["performed"])
            self.assertEqual(r["needs"], "human approval")
        gates = [g["gate"] for g in self.c.state()["gates"]]
        self.assertEqual(sorted(gates), sorted(pc.GOVERNANCE["human_only"]))
        self.assertEqual((tree_hash(PROD), pc.GOVERNANCE_SHA), (prod, gov))

    def test_no_planned_action_is_human_only_and_no_profile_file_changes(self):
        before = tree_hash(PROFILES)
        out = self.c.tick()
        self.assertTrue(out["actions"])
        for a in out["actions"]:
            self.assertNotIn(a["action"], pc.GOVERNANCE["human_only"])
            if a.get("hypothesis"):
                self.assertIn(a["hypothesis"]["action"], pc.GOVERNANCE["auto_actions"])
        self.assertEqual(tree_hash(PROFILES), before)

    def test_ledger_write_outside_state_dir_is_refused(self):
        with self.assertRaises(PermissionError):
            pc.check_write(self.tmp / "elsewhere.jsonl", [self.tmp / "state"])

    def test_budget_constant_is_unchanged(self):
        self.assertEqual(pc.GOVERNANCE["budget"]["max_generations_per_run"], 4)


class Identity(Base):
    def test_same_family_is_reported_until_another_family_reviews(self):
        self.assertEqual(self.c.summary()["independence"], "same_model_family")
        self.assertTrue(any("one model family" in x for x in self.c.summary()["limits"]))
        fixture_assessment(self.evidence, "gen-005", "invalidated", family="claude")
        self.c.assess_evidence()
        self.assertEqual(self.c.summary()["independence"], "same_model_family")
        fixture_assessment(self.evidence, "gen-002", "valid", family="gpt")
        self.c.assess_evidence()
        self.assertEqual(self.c.summary()["independence"], "cross_family_review_present")

    def test_mode_label_is_carried_into_campaigns(self):
        self.c.tick()
        self.assertEqual(self.c.state()["campaigns"]["camp-002"]["identity"]["mode"], "simulation")


class Dashboard(Base):
    def test_publish_uses_the_existing_campaign_block_and_invents_no_result(self):
        self.c.tick()
        pub = self.tmp / "pub"
        data = json.loads((REAL / "evolution.json").read_text())
        dpub.refresh(data, REAL, pub, trigger="test")
        before = json.loads((pub / "current" / "data" / "evolution.json").read_text())
        st = self.c.publish(pub)
        self.assertEqual(st["state"], "ok")
        cur = json.loads((pub / "current" / "data" / "evolution.json").read_text())
        self.assertEqual(cur["campaign"]["state"], "blocked")  # SE lane is held
        self.assertTrue(any("evidence assessment pending" in b for b in cur["campaign"]["blockers"]))
        self.assertIn("0 generation(s) count as improvement evidence", cur["campaign"]["outcome"])
        self.assertEqual(cur["generations"], before["generations"])  # results untouched
        self.assertNotIn(str(self.tmp), json.dumps(cur))

    def test_publish_without_a_release_is_a_noop_not_a_fabrication(self):
        self.assertIsNone(self.c.publish(self.tmp / "empty"))


if __name__ == "__main__":
    unittest.main()
