"""Walkthrough of the program controller on the REAL gen-002..005 decision records, in a temp state directory.
SIMULATION: the evidence overlay is a STUB with PR #33's return shape; assessments and authorizations are labelled FIXTURE and are not findings or approvals. No generation is executed.
Run: python3 -m tests.program_demo"""
import collections
import json
import shutil
import tempfile
from pathlib import Path

from outer_loop.intelligence import principal_program as pp
from outer_loop.intelligence import principal_program_evidence as ev
from tests.test_principal_program import GENS, StubEq, auth, copy_records, fake_decision


def say(step: str, **kv):
    print(f"[{step}] " + "; ".join(f"{k}={v}" for k, v in kv.items()))


def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    state, REAL, table = tmp / "state", copy_records(tmp / "evo"), {}
    ev._eq = StubEq(table)
    try:
        c = pp.Controller(state, REAL, mode="simulation", identity={"runtime": "demo"})
        k = c.import_campaign("camp-001", "software_engineering", GENS)
        say("1 import real campaign", status=k["status"], end_reason=k["end_reason"], generations=k["generations_run"], verdicts=[g["verdict"] for g in k["generations"]])

        t = c.tick()
        say("2 plan, no assessments", held=c.summary()["held_lanes"], planned_lanes=sum(1 for a in t["actions"] if a["action"] == "plan_campaign"),
            objectives=sorted({a["objective"] for a in t["actions"] if a["action"] == "plan_campaign"}))

        try:
            c.record_generation("camp-001", fake_decision(tmp / "x.json", "gen-006"))
        except pp.BudgetSpent as ex:
            say("3 budget not overridable", refused=str(ex)[:70])

        table.update({"gen-005": "disputed", "gen-002": "reviewed_informational"})  # FIXTURE statuses
        c.tick()
        rep = next(k for k, v in c.state()["campaigns"].items() if v["objective"] == "evaluator_repair")
        say("4 disputed evidence", se_campaign=rep, objective="evaluator_repair", addresses=c.state()["campaigns"][rep]["charter"]["addresses"],
            independence=c.summary()["independence"])

        try:
            c.authorize(rep, auth(c, rep, authorized_by="claude"))
        except PermissionError as ex:
            say("5 self-authorization", refused=str(ex))
        c.authorize(rep, auth(c, rep))
        c.start_campaign(rep)
        ux = "camp-002"
        c.authorize(ux, auth(c, ux))
        c.start_campaign(ux)
        say("6 two lanes running", se=c.state()["campaigns"][rep]["status"], ux=c.state()["campaigns"][ux]["status"])

        c.begin_job(rep, "freeze-repair-gen", side_effecting=True)
        c2 = pp.Controller(state, REAL, mode="simulation", identity={"runtime": "demo"})  # worker dies; controller restarts
        c2.recover()
        S = c2.state()["campaigns"]
        say("7 interruption", se=S[rep]["status"], blockers=S[rep]["blockers"], ux=S[ux]["status"], ux_can_run=c2.can_run_generation(ux))
        c2.reconcile(rep, "freeze-repair-gen", "not_started", by="auditor")
        say("8 reconciled by another party", se=c2.state()["campaigns"][rep]["status"])

        c2.record_generation(rep, fake_decision(tmp / "g6.json", "gen-006", "inconclusive", "stop_budget"))  # FIXTURE generation
        c2.tick()
        nxt = [v for v in c2.state()["campaigns"].values() if v["domain"] == "software_engineering" and v["status"] == "awaiting_authorization"]
        say("9 successor", campaign=nxt[0]["campaign_id"], objective=nxt[0]["objective"], predecessor=nxt[0]["predecessor"],
            hypothesis=nxt[0]["charter"]["hypothesis"]["action"], budget=nxt[0]["budget"], status=nxt[0]["status"])

        r = c2.attempt("production_profile_change")
        say("10 human-only action", performed=r["performed"], needs=r["needs"])
        say("11 dashboard block", **c2.dashboard_campaign())
        kinds = collections.Counter(e["kind"] for e in c2.ledger.entries())
        say("12 ledger", entries=c2.state()["seq"], head=c2.state()["head"][:12], kinds=dict(kinds))
        print(json.dumps({"limits": c2.summary()["limits"]}, indent=1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
