"""
Scenario 24 (Level 7, Gate 3): the manager's deterministic half.

No LLM and no Desktop. This proves what outer_loop owns -- the snapshot, the
alert catalogue, the allowlist, the autonomy gating and the playbook files --
not that a live Desktop session follows its playbook (that is operational).

  [1] Catalogue + fixtures: the catalogue validates; a row naming an action off
      the allowlist (or an assisted `execute`) is refused; every catalogue row
      has a recorded snapshot fixture, and all fixtures produce the expected
      action class in plan-only mode, in both modes.
  [2] A tripped rail turns an unattended action into a proposal (breaker open,
      3 runs in flight, PAUSE, non-pilot) and says why; `safe` rows are never
      downgraded.
  [3] A live snapshot of a real base dir: stuck lock, open breaker, backlog
      empty, an ESCALATION observation, unreviewed findings (unknown first),
      a failed hold-out round, failing scheduler rows; `_policy` is excluded.
  [4] Executing: kill_run runs once and a second sighting escalates; pause_all
      writes PAUSE (and the rails then refuse a run); freeze_lessons stops the
      gate from activating a lesson while a human still can; `manager_execute`
      refuses non-execute classes and non-allowlisted actions.
  [5] Playbooks: five SKILL.md with frontmatter and the required sections, the
      catalogue markdown is generated from the JSON, every tool a playbook names
      exists, and sync_playbooks --check/--apply touches only its own five dirs.

Run:  python -m outer_loop.scenarios.scenario_24_manager
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from .. import backlog_graph, git_ops, manager_plan as mp, policy_lifecycle as lc, rails
from ..scripts import sync_playbooks
from .scenario_20_cloud_findings_audit import _north_star, _seed_project


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def main() -> int:
    print(f"\n{'=' * 72}\nGate 3: the manager's deterministic half\n{'=' * 72}")
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario24-"))
    base = tmp / "home"
    base.mkdir()
    import os

    saved = os.environ.pop("OUTER_LOOP_RAILS_DISABLED", None)  # this scenario exercises the real rails
    try:
        # ---------------------------------------------------------------- [1]
        print("[1] catalogue, allowlist, fixtures ...")
        cat = mp.load_catalogue()
        ids = [r["id"] for r in cat["alerts"]]
        _check(len(ids) == 8, f"the plan's catalogue has 8 rows, got {len(ids)}")
        bad = json.loads(json.dumps(cat))
        bad["alerts"][0]["unattended"]["action"] = "delete_everything"
        tmp_cat = tmp / "bad.json"
        tmp_cat.write_text(json.dumps(bad))
        try:
            mp.load_catalogue(tmp_cat)
            raise AssertionError("a non-allowlisted action was accepted")
        except ValueError as exc:
            _check("allowlist" in str(exc), str(exc))
        bad2 = json.loads(json.dumps(cat))
        bad2["alerts"][0]["assisted"]["class"] = "execute"
        tmp_cat.write_text(json.dumps(bad2))
        try:
            mp.load_catalogue(tmp_cat)
            raise AssertionError("assisted execute accepted")
        except ValueError:
            pass
        fixtures = mp.load_fixtures()
        _check(len(fixtures) >= 10, f"the plan asks for about 10 fixtures, have {len(fixtures)}")
        covered = set()
        for fx in fixtures:
            res = mp.run_fixture(fx, cat)
            for mode, r in res.items():
                _check(r["ok"], f"{fx['name']} [{mode}]: got {r['got']} want {r['want']}")
            for line in fx["expect"]["assisted"]:
                covered.add(line.split(":")[0])
        _check(covered == set(ids), f"catalogue rows without a fixture: {set(ids) - covered}")
        # plan-only never touches state: planning twice is identical and plan() takes no base dir
        fx0 = next(f for f in fixtures if f["name"] == "11_backlog_empty_pilot_green")
        _check(mp.plan(fx0["snapshot"], mode="unattended", pilot=["alpha"]) == mp.plan(fx0["snapshot"], mode="unattended", pilot=["alpha"]), "plan must be deterministic")
        print(f"    ok: 8 rows, {len(fixtures)} fixtures, every row covered, every fixture matches in both modes; off-allowlist and assisted-execute rows refused")

        # ---------------------------------------------------------------- [2]
        print("[2] a tripped rail turns an unattended action into a proposal ...")
        by = {f["name"]: f for f in fixtures}
        for name, why in (("13_rail_tripped_breaker", "rails_green"), ("14_rail_tripped_wip_full", "rails_green"), ("15_paused", "rails_green"), ("12_backlog_empty_not_pilot", "pilot")):
            p = mp.plan(by[name]["snapshot"], mode="unattended", pilot=by[name]["pilot"])
            drafting = next(a for a in p["actions"] if a["alert"] == "BACKLOG_EMPTY")
            _check(drafting["class"] == "propose" and why in drafting["downgraded_by"], f"{name}: {drafting}")
        ok = mp.plan(by["11_backlog_empty_pilot_green"]["snapshot"], mode="unattended", pilot=["alpha"])
        _check(ok["actions"][0]["class"] == "execute" and ok["actions"][0]["downgraded_by"] == [], "green rails + pilot executes")
        # safe rows survive every tripped rail
        snap = json.loads(json.dumps(by["09_judge_below_bar"]["snapshot"]))
        snap["paused"] = {"reason": "operator"}
        snap["wip"]["active"] = 3
        _check(mp.plan(snap, mode="unattended")["actions"][0]["class"] == "execute", "freezing is a safe row and must not be downgraded")
        sched = mp.plan(by["07_scheduler_non_success"]["snapshot"], mode="assisted")["actions"]
        _check(sorted(a["classification"] for a in sched) == ["infra", "prompt"], f"classification {[a['classification'] for a in sched]}")
        rv = mp.plan(by["08_findings_awaiting_review"]["snapshot"], mode="assisted")["actions"][0]["ranked"]
        _check(rv == ["audit-1/c-unknown", "audit-1/c-low", "audit-1/c-pass-high"], f"review ranking {rv}")
        print("    ok: breaker, WIP, PAUSE and non-pilot each downgrade drafting and name the reason; freezing is never downgraded; failures classified; review queue ranked unknown first")

        # ---------------------------------------------------------------- [3]
        print("[3] live snapshot of a real base dir ...")
        for pid in ("alpha", "beta"):
            _seed_project(base, pid, _north_star(["c1"]))
        git_ops.init_project(base, "_policy", assign_port=False)
        rails.admit_run_start(base, "alpha", 1)
        lp = rails._lock_path(base, "alpha")
        lock = json.loads(lp.read_text())
        lock["started_at"] = "2026-01-01T00:00:00+00:00"
        lock["touched_at"] = rails._iso(rails._now())  # alive, but far past the wall-clock cap
        lp.write_text(json.dumps(lock))
        for _ in range(3):
            rails.record_outcome(base, "beta", False, detail="boom")
        backlog_graph.log_observation(base, "alpha", summary="ESCALATION: the maker could not reach the payments API")
        backlog_graph.log_observation(base, "alpha", summary="the header looked cramped on mobile")
        ws = base / "workspace" / "alpha"
        findings = [
            {"acceptance_criterion_id": "c-1", "pass": True, "verdict": "pass", "confidence": 0.9},
            {"acceptance_criterion_id": "c-2", "pass": False, "verdict": "unknown", "reason": "unreachable"},
            {"acceptance_criterion_id": "c-3", "pass": False, "verdict": "fail", "confidence": 0.3},
        ]
        git_ops.write_and_commit_outer_loop_files(ws, {"audits/audit-1/findings.json": git_ops.dump_json(findings)}, message="seed audit")
        git_ops.write_and_commit_outer_loop_files(ws, {"judge_replay/rounds.json": git_ops.dump_json([{"replay_id": "r1", "ok": False, "failed": ["kappa 0.400 < 0.6"], "kappa": 0.4}])}, message="seed failing round")
        triggers = [{"id": "t1", "name": "audit-cycle", "enabled": True, "last_run": {"status": "FAILED", "error": "network timeout"}}]
        snap = mp.collect(base, triggers=triggers)
        _check(set(snap["projects"]) == {"alpha", "beta"}, f"_policy must not appear: {set(snap['projects'])}")
        a, b = snap["projects"]["alpha"], snap["projects"]["beta"]
        _check(a["lock"] and a["lock"]["age_s"] > snap["wallclock_s"], f"stuck lock {a['lock']}")
        _check(b["breaker"]["open"] and not b["admit"] and "BREAKER_OPEN" in b["reasons"], f"{b['breaker']}")
        _check([o["summary"][:10] for o in a["escalation_observations"]] == ["ESCALATION"], "only the ESCALATION observation is flagged")
        _check(len(a["pending_reviews"]) == 3 and a["judge"]["last_ok"] is False, f"{a['pending_reviews']} {a['judge']}")
        _check(b["backlog"]["todo"] == 0 and a["backlog"]["todo"] == 0, "no backlog entries seeded")
        planned = mp.plan(snap, mode="assisted", pilot=["alpha"])
        got = {(x["alert"], x["project"]) for x in planned["actions"]}
        want = {("RUN_STUCK", "alpha"), ("REPEATED_FAILURES", "beta"), ("JUDGE_BELOW_BAR", "alpha"), ("SCHEDULER_NON_SUCCESS", None), ("ESCALATION_OBSERVATION", "alpha"),
                ("FINDINGS_AWAITING_REVIEW", "alpha"), ("BACKLOG_EMPTY", "alpha"), ("BACKLOG_EMPTY", "beta")}
        _check(got == want, f"missing {want - got} extra {got - want}")
        _check(all(x["class"] in ("propose", "escalate") for x in planned["actions"]), "assisted mode must never execute")
        un = mp.plan(snap, mode="unattended", pilot=["alpha"])
        cls = {(x["alert"], x["project"]): x["class"] for x in un["actions"]}
        _check(cls[("RUN_STUCK", "alpha")] == "execute" and cls[("JUDGE_BELOW_BAR", "alpha")] == "execute", f"{cls}")
        _check(cls[("BACKLOG_EMPTY", "alpha")] == "execute" and cls[("BACKLOG_EMPTY", "beta")] == "propose", "pilot alpha has rails green (drafting does not touch the stuck run's worktree) -> execute; beta is not the pilot -> propose")
        _check(cls[("REPEATED_FAILURES", "beta")] == "escalate", f"{cls}")
        print("    ok: stuck lock, open breaker, ESCALATION-only observation, 3 unreviewed findings, failed round and trigger failure all detected; `_policy` excluded; assisted never executes")

        # ---------------------------------------------------------------- [4]
        print("[4] executing the allowlisted actions ...")
        kill = next(x for x in un["actions"] if x["alert"] == "RUN_STUCK")
        r = mp.execute(base, kill)
        _check(r["executed"] and r["result"]["released"] is True and rails.get_lock(base, "alpha") is None, f"{r}")
        _check(mp.kill_attempts(base) == {"alpha": 1}, "the kill is counted")
        os.environ["OUTER_LOOP_RUN_MIN_INTERVAL_S"] = "0"
        rails.admit_run_start(base, "alpha", 2)
        lock = json.loads(lp.read_text())
        lock["started_at"] = "2026-01-01T00:00:00+00:00"
        lp.write_text(json.dumps(lock))
        again = mp.plan(mp.collect(base), mode="unattended", pilot=["alpha"])
        stuck = next(x for x in again["actions"] if x["alert"] == "RUN_STUCK")
        _check(stuck["class"] == "escalate" and stuck["action"] == "notify_operator", f"a second sighting must escalate: {stuck}")
        _check(mp.execute(base, {**kill})["executed"] is False, "a second kill_run is refused")
        rails.release_run(base, "alpha")
        os.environ.pop("OUTER_LOOP_RUN_MIN_INTERVAL_S")
        refuse = mp.execute(base, {"class": "propose", "action": "pause_all", "project": None})
        _check(refuse["executed"] is False, "a proposal must not execute")
        refuse = mp.execute(base, {"class": "execute", "action": "rm_rf", "project": None})
        _check(refuse["executed"] is False and "allowlist" in refuse["reason"], f"{refuse}")
        dele = mp.execute(base, {"class": "execute", "action": "start_drafting", "project": "alpha"})
        _check(dele["executed"] is False and dele.get("delegated") == "start_drafting", f"{dele}")
        # freeze: the gate cannot activate, a human still can
        _check(lc.frozen(base) is None, "not frozen yet")
        cand = lc.add_lesson(base, "alpha", rule="Empty tables should say why they are empty.", when="a criterion about empty data", dimensions=["states"], evidence_runs=["operator"])
        fr = next(x for x in un["actions"] if x["alert"] == "JUDGE_BELOW_BAR")
        _check(mp.execute(base, fr)["executed"] and lc.frozen(base), "freeze_lessons executed")
        try:
            lc.transition(base, "alpha", cand["entry_id"], "active", actor="gate", gate_id="g-1")
            raise AssertionError("gate activated a lesson while frozen")
        except lc.PolicyViolation as exc:
            _check(exc.code == "LESSONS_FROZEN", exc.code)
        _check(lc.transition(base, "alpha", cand["entry_id"], "active", actor="human")["status"] == "active", "a human may still activate")
        _check(lc.unfreeze(base) and lc.frozen(base) is None, "unfreeze")
        # pause: written, honoured by the rails
        bud = {"alert": "BUDGET_CAP", "class": "execute", "action": "pause_all", "project": None}
        _check(mp.execute(base, bud)["executed"] and rails.is_paused(base), "pause_all wrote PAUSE")
        try:
            rails.admit_run_start(base, "beta", 1)
            raise AssertionError("a run started under PAUSE")
        except rails.RailsRefusal as exc:
            _check(exc.code == "PAUSED", exc.code)
        paused_plan = mp.plan(mp.collect(base), mode="unattended", pilot=["alpha"])
        _check(all(x["class"] != "execute" or x["action"] in ("pause_all", "freeze_lessons") for x in paused_plan["actions"]), "under PAUSE only safe actions may execute")
        rails.resume(base)
        # handled observations drop out of the snapshot
        obs = mp.collect(base)["projects"]["alpha"]["escalation_observations"]
        mp.mark_observations_handled(base, "alpha", [o["observation_id"] for o in obs])
        _check(mp.collect(base)["projects"]["alpha"]["escalation_observations"] == [], "handled observation reappeared")
        print("    ok: kill once then escalate; proposals, off-allowlist and delegated actions do not run; freeze blocks the gate but not a human; PAUSE blocks starts; handled observations disappear")

        # ---------------------------------------------------------------- [5]
        print("[5] playbooks + sync ...")
        pdir = sync_playbooks.PLAYBOOK_DIR
        _check(set(sync_playbooks.OWNED) == {"operate-outer-loop", "morning-review", "triage-escalation", "dream", "calibrate"}, "the plan's five playbooks")
        mcp_src = (Path(__file__).resolve().parent.parent / "mcp_server.py").read_text()
        known_external = {"list_triggers", "start_backlog_draft"}
        for name in sync_playbooks.OWNED:
            text = (pdir / name / "SKILL.md").read_text()
            m = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
            _check(m and m.group(1) == name and len(m.group(2)) > 40, f"{name}: frontmatter")
            for section in ("## Preconditions", "## Output contract", "## Evidence required to claim done"):
                _check(section in text, f"{name}: missing {section}")
            _check(len(text.splitlines()) < 80, f"{name}: keep SKILL.md short ({len(text.splitlines())} lines)")
            for tool in set(re.findall(r"`((?:ol_|manager_|dream_|judge_replay_|golden_label_|curriculum_|benefit_)[a-z_]+)(?:\(|`)", text)):
                _check(f"def {tool}(" in mcp_src or tool in known_external, f"{name}: names tool `{tool}` that mcp_server does not define")
        _check(not sync_playbooks.render(), "alert_catalogue.md must already match alert_catalogue.json (run sync_playbooks --render)")
        _check("[alert catalogue](alert_catalogue.md)" in (pdir / "operate-outer-loop" / "SKILL.md").read_text(), "operate-outer-loop links the catalogue")
        target = tmp / "scheduled-tasks"
        target.mkdir()
        (target / "heartbeat").mkdir()
        (target / "heartbeat" / "SKILL.md").write_text("scheduler-owned prompt\n")
        _check(sync_playbooks.main(["--check", "--target", str(target)]) == 1, "empty target is drift")
        _check(sync_playbooks.main(["--apply", "--target", str(target)]) == 0 and sync_playbooks.main(["--check", "--target", str(target)]) == 0, "apply then in sync")
        (target / "dream" / "SKILL.md").write_text("edited in place\n")
        _check(sync_playbooks.main(["--check", "--target", str(target)]) == 1, "an edited copy is drift")
        sync_playbooks.main(["--apply", "--target", str(target)])
        _check(sync_playbooks.main(["--check", "--target", str(target)]) == 0, "apply restores")
        _check((target / "heartbeat" / "SKILL.md").read_text() == "scheduler-owned prompt\n", "a task directory the sync does not own must be untouched")
        _check(sync_playbooks.main(["--check", "--target", str(tmp / "nope")]) == 2, "missing target refused")
        print("    ok: five playbooks (frontmatter, required sections, short), catalogue md generated, named tools exist, sync touches only its own dirs and is idempotent")

        print("\nPASS: Gate 3 -- snapshot, alert catalogue + allowlist, autonomy gating, 17 fixtures in plan-only mode, executors, playbooks + sync")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        import traceback

        traceback.print_exc()
        return 1
    finally:
        if saved is not None:
            os.environ["OUTER_LOOP_RAILS_DISABLED"] = saved
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
