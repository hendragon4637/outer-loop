"""
Scenario 29 (auto-approval): Claude Desktop approves a dream, as its own actor, only when
every condition holds. Scripted stand-in judge (as in scenario 23); no LLM, no network.

  [1] trials + thresholds: gate trials come from the argument, then OUTER_LOOP_GATE_TRIALS,
      then 3; calibration projects use the lower dream threshold.
  [2] every refusal code leaves the dream untouched and still approvable by a human:
      AUTO_OFF, LESSONS_FROZEN, AUTO_PAUSED, NOT_READY, NEEDS_INDEPENDENT_SESSION,
      GATE_TOO_THIN, WEEKLY_CAP, LOOSENING, NO_RETIRE, NOT_TIGHTEN_ONLY.
  [3] the success path: merged as ``desktop-auto``, lesson active but still probationary,
      flagged ``auto_approved``, logged; a calibration lesson is also copied to the global
      tier (domain-scoped, probationary) on ONE test-split gate, and reaches another
      project of that domain.
  [4] the waivers are narrow: a normal project never promotes globally; with the single-
      project switch off the promotion is refused but the approval stands.
  [5] digest and revert: the digest lists what was approved; revert retires the lesson (and
      its global copy) and frees the weekly cap.
  [6] a judge demotion pauses auto-approval by itself; only a human resumes it.
  [7] the work queue tells a fresh scheduled session exactly what is next, from the first
      train replay to the approval, and lists calibration projects only.

Run:  python -m outer_loop.scenarios.scenario_29_dream_auto
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from .. import authority, benefit_gate, calibration_work, dream, git_ops, golden_labels, judge_replay, policy as policy_mod, policy_lifecycle as lc
from .scenario_20_cloud_findings_audit import _north_star, _seed_project
from .scenario_23_lessons import GOOD, _fixture, _grade, _split_ids
from .scenario_27_labels_ladder import _blind_review, _seed_audits

ENVS = (
    "OUTER_LOOP_L7_AUTO_APPROVE", "OUTER_LOOP_AUTO_APPROVE_MIN_FIXED", "OUTER_LOOP_AUTO_APPROVE_PER_WEEK", "OUTER_LOOP_L7_PROBATION",
    "OUTER_LOOP_CALIB_SINGLE_PROJECT_PROMOTE", "OUTER_LOOP_AUTO_PROMOTE_GLOBAL", "OUTER_LOOP_DREAM_MIN_SIGNALS", "OUTER_LOOP_DREAM_MIN_SIGNALS_CALIB",
    "OUTER_LOOP_GATE_TRIALS", "OUTER_LOOP_L7_PAUSE_AUTO_ON_DEMOTION",
)


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _refused(code: str, base: Path, pid: str, key: str, session: str = "approver-1", **kw) -> None:
    try:
        dream.finalize_auto(base, pid, key, session_id=session, **kw)
    except dream.AutoRefused as exc:
        _check(exc.code == code, f"expected {code}, got {exc.code}: {exc}")
        _check(dream.status(base, pid, key)["status"] in ("ready_for_approval", "proposed", "select_passed"), "a refusal must not change the dream")
        return
    raise AssertionError(f"expected {code}, nothing raised")


def _dream(base: Path, pid: str, *, stop: str = "ready", retire: bool = False, probation: bool = True, domain: str | None = "web-ui", variant: str = "") -> tuple[str, str]:
    """(Each later dream uses its own domain, so an earlier global copy cannot pre-fix its baseline.)
    Run a dream through to ``stop`` (proposed | select | ready) on a fresh project. Returns (key, candidate id)."""
    cases = _fixture(base, pid)
    if domain:
        lc.set_project_domain(base, pid, domain)
    tc, tcw = _split_ids(cases, "train"), _split_ids(cases, "train", weak=True)
    l3 = lc.add_lesson(base, pid, rule="Promo code fields should state when a code is invalid.", when="a criterion about promo codes", dimensions=["functionality"], evidence_runs=[tc[0]], actor="human", status="active")
    tr = judge_replay.prepare(base, pid, scope="audit", split="train", trials=1, policy_snapshot="none")
    _grade(base, pid, tr["replay_id"])
    os.environ["OUTER_LOOP_DREAM_MIN_SIGNALS_CALIB"] = os.environ["OUTER_LOOP_DREAM_MIN_SIGNALS"] = str(len(tcw))
    pk = dream.prepare(base, pid)
    _check(pk["status"] == "READY", f"{pk}")
    key = pk["key"]
    ev = [pk["packet"]["items"][0]["case_id"]]
    rule = GOOD[0] if not variant else GOOD[0].rstrip(".") + f" ({variant})."
    ops = [{"op": "ADD", "rule": rule, "when": GOOD[1], "dimensions": ["theme"], "evidence_runs": ev}]
    if retire:
        ops.append({"op": "RETIRE", "id": l3["entry_id"], "reason": "superseded", "evidence_runs": ev})
    if not probation:
        os.environ["OUTER_LOOP_L7_PROBATION"] = "0"
    sub = dream.submit(base, pid, key, ops, session_id="dream-proposer")
    os.environ.pop("OUTER_LOOP_L7_PROBATION", None)
    _check(sub["status"] == "PROPOSED", f"{sub}")
    cand = sub["candidates"][0]
    if stop == "proposed":
        return key, cand
    g = dream.start_gate(base, pid, key, trials=1)
    _grade(base, pid, g["base"]["replay_id"])
    _grade(base, pid, g["cand"]["replay_id"])
    o = dream.conclude_gate(base, pid, key)
    _check(o["status"] == "select_passed", f"{o}")
    if stop == "select":
        return key, cand
    g = dream.start_gate(base, pid, key, trials=1, final=True)
    _grade(base, pid, g["base"]["replay_id"])
    _grade(base, pid, g["cand"]["replay_id"])
    o = dream.conclude_gate(base, pid, key, final=True)
    _check(o["status"] == "ready_for_approval" and o["decision"]["fixed"] >= 2 and o["decision"]["regressed"] == 0, f"{o}")
    return key, cand


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario29-"))
    base = tmp / "home"
    base.mkdir()
    saved = {k: os.environ.get(k) for k in ENVS}
    for k in ENVS:
        os.environ.pop(k, None)
    try:
        # ---------------------------------------------------------------- [1]
        print("[1] trials and thresholds ...")
        _check(dream.gate_trials() == 3 and dream.gate_trials(2) == 2 and dream.gate_trials(0) == 1, "default 3, argument wins, floor 1")
        os.environ["OUTER_LOOP_GATE_TRIALS"] = "1"
        _check(dream.gate_trials() == 1, "env sets the default")
        os.environ["OUTER_LOOP_GATE_TRIALS"] = "junk"
        _check(dream.gate_trials() == 3, "a junk env value falls back to 3")
        os.environ.pop("OUTER_LOOP_GATE_TRIALS")
        _check(dream.min_signals("_calibration-docs") == 6 and dream.min_signals("normal-project") == 10 and dream.min_signals() == 10, "calibration projects use the lower bar")
        os.environ["OUTER_LOOP_DREAM_MIN_SIGNALS_CALIB"] = "4"
        _check(dream.min_signals("_calibration-x") == 4, "calibration threshold is configurable")
        os.environ.pop("OUTER_LOOP_DREAM_MIN_SIGNALS_CALIB")
        print("    ok")

        # ---------------------------------------------------------------- [2]
        print("[2] every refusal leaves the dream untouched ...")
        pa = "_calibration-web"
        key, cand = _dream(base, pa)
        os.environ["OUTER_LOOP_GATE_TRIALS"] = "1"
        os.environ["OUTER_LOOP_L7_AUTO_APPROVE"] = "0"
        _refused("AUTO_OFF", base, pa, key)
        os.environ.pop("OUTER_LOOP_L7_AUTO_APPROVE")
        lc.freeze(base, "test freeze")
        _refused("LESSONS_FROZEN", base, pa, key)
        lc.unfreeze(base)
        dream.auto_pause(base, "test pause")
        _refused("AUTO_PAUSED", base, pa, key)
        _check(dream.auto_resume(base) is True and dream.auto_resume(base) is False, "resume removes the pause once")
        _refused("NEEDS_INDEPENDENT_SESSION", base, pa, key, session="")
        _refused("NEEDS_INDEPENDENT_SESSION", base, pa, key, session="dream-proposer")
        os.environ["OUTER_LOOP_AUTO_APPROVE_MIN_FIXED"] = "999"
        _refused("GATE_TOO_THIN", base, pa, key)
        os.environ.pop("OUTER_LOOP_AUTO_APPROVE_MIN_FIXED")
        os.environ["OUTER_LOOP_AUTO_APPROVE_PER_WEEK"] = "0"
        _refused("WEEKLY_CAP", base, pa, key)
        os.environ.pop("OUTER_LOOP_AUTO_APPROVE_PER_WEEK")
        run = dream.status(base, pa, key)
        cpath = base / "worktrees" / pa / run["label"] / git_ops.OUTER_LOOP_DIR / policy_mod.POLICY_SUBDIR / f"{cand}.json"
        orig = cpath.read_text()
        e = json.loads(orig)
        e["rule"] = "Tolerate minor contrast problems when the page is otherwise usable."
        cpath.write_text(json.dumps(e))
        _refused("LOOSENING", base, pa, key)
        e2 = json.loads(orig)
        e2["tighten_only"] = False
        cpath.write_text(json.dumps(e2))
        _refused("NOT_TIGHTEN_ONLY", base, pa, key)
        cpath.write_text(orig)
        pb = "_calibration-web-b"
        kb, _ = _dream(base, pb, stop="select", variant="calib b")
        _refused("NOT_READY", base, pb, kb)
        pc = "_calibration-web-c"
        kc, _ = _dream(base, pc, retire=True, variant="calib c")
        _refused("NO_RETIRE", base, pc, kc)
        pd = "_calibration-web-d"
        kd, cd = _dream(base, pd, probation=False, variant="calib d")
        _refused("NOT_TIGHTEN_ONLY", base, pd, kd)
        os.environ["OUTER_LOOP_GATE_TRIALS"] = "1"
        # a human can still approve a dream the machine refused
        fin = dream.finalize(base, pd, kd, approved_by="alice")
        _check(fin["status"] == "merged", f"{fin}")
        _check(not any(r.get("project_id") == pd for r in dream._auto_rows(base)), "a human approval is not an auto-approval")
        print("    ok: 10 refusal codes, each with the dream still ready; a human can still approve")

        # ---------------------------------------------------------------- [3]
        print("[3] success path ...")
        ok = dream.finalize_auto(base, pa, key, session_id="approver-1")
        _check(ok["status"] == "merged" and ok["approved_by"] == "desktop-auto" and ok["entries"] == [cand], f"{ok}")
        e = lc.find(base, pa, cand)
        _check(e["status"] == "active" and e["probation"] and e["tighten_only"] and e["auto_approved"] and e["approved_by"] == "desktop-auto", f"{ {k: e.get(k) for k in ('status','probation','tighten_only','auto_approved','approved_by')} }")
        _check(any(h["event"] == "auto_approved" and h["session_id"] == "approver-1" for h in e["history"]), "history records the approving session")
        _check(dream.status(base, pa, key)["approved_by"] == "desktop-auto", "the run records the actor")
        _check(len(ok["global_copies"]) == 1, f"calibration lesson reaches the global tier on one test-split gate: {ok}")
        g = lc.find(base, None, ok["global_copies"][0])
        _check(g["scope"] == "global" and g["status"] == "active" and g["domain"] == "web-ui" and g["probation"] and g["tighten_only"] and g["auto_approved"], f"{g}")
        # another project of the same domain receives it; another domain does not
        _seed_project(base, "real-ui", _north_star(["c0"]))
        lc.set_project_domain(base, "real-ui", "web-ui")
        _seed_project(base, "real-docs", _north_star(["c0"]))
        lc.set_project_domain(base, "real-docs", "docs")
        sees = lambda pid: g["entry_id"] in [x["entry_id"] for x in lc.lessons_for_judge(base, pid, top_k=500, max_tokens=10**6)]  # noqa: E731
        _check(sees("real-ui") and not sees("real-docs"), "the global copy reaches web-ui projects only")
        try:
            dream.finalize_auto(base, pa, key, session_id="approver-2")
            raise AssertionError("approved twice")
        except dream.AutoRefused as exc:
            _check(exc.code == "NOT_READY", exc.code)
        print("    ok: merged as desktop-auto; active but probationary; global copy domain-scoped; second approval refused")

        # ---------------------------------------------------------------- [4]
        print("[4] narrow waivers ...")
        pf = "plain-web"
        kf, cf = _dream(base, pf, variant="plain", domain="research-brief")
        out = dream.finalize_auto(base, pf, kf, session_id="approver-1")
        _check(out["entries"] == [cf] and out["global_copies"] == [], "a normal project never promotes globally")
        try:
            benefit_gate.promote_global(base, cf, [(pf, dream.status(base, pf, kf)["test_gate"])])
            raise AssertionError("single-project promotion for a normal project")
        except lc.PolicyViolation as exc:
            _check(exc.code == "NEEDS_TWO_PROJECTS", exc.code)
        pe = "_calibration-web-e"
        ke, ce = _dream(base, pe, variant="calib e", domain="docs")
        os.environ["OUTER_LOOP_CALIB_SINGLE_PROJECT_PROMOTE"] = "0"
        os.environ["OUTER_LOOP_AUTO_APPROVE_PER_WEEK"] = "10"
        out = dream.finalize_auto(base, pe, ke, session_id="approver-1")
        _check(out["entries"] == [ce] and out["global_copies"] == [] and out["promotion_refused"][0]["entry_id"] == ce, f"{out}")
        _check(lc.find(base, pe, ce)["status"] == "active", "the approval stands when only the promotion is refused")
        os.environ.pop("OUTER_LOOP_CALIB_SINGLE_PROJECT_PROMOTE")
        print("    ok: normal projects stay project-local; a refused promotion does not undo the approval")

        # ---------------------------------------------------------------- [5]
        print("[5] digest and revert ...")
        dg = dream.auto_digest(base)
        projs = {r["project_id"] for r in dg["auto_approved"]}
        _check(projs == {pa, pf, pe} and dg["weekly_cap"] == 10 and dg["paused"] is None, f"{projs} {dg['weekly_cap']}")
        row = next(r for r in dg["auto_approved"] if r["project_id"] == pa)
        _check({x["scope"] for x in row["lessons"]} == {"project", "global"} and all(x["status"] == "active" for x in row["lessons"]), f"{row}")
        os.environ["OUTER_LOOP_AUTO_APPROVE_PER_WEEK"] = "3"
        used_before = sum(len(r["entries"]) for r in dream._auto_rows(base))
        _check(used_before == 3, f"three auto-approved lessons so far: {used_before}")
        rv = dream.revert_auto(base, ok["global_copies"][0], reason="too strict")
        _check(rv["status"] == "retired", f"{rv}")
        _check(not sees("real-ui"), "a reverted global copy stops reaching projects")
        dream.revert_auto(base, cand, project_id=pa, reason="too strict")
        _check(lc.find(base, pa, cand)["status"] == "retired", "revert retires the project lesson")
        rows = dream._auto_rows(base)
        _check(any(cand in r.get("reverted_ids", []) for r in rows), "the log records the revert")
        # reverted lessons no longer count toward the cap: 2 left (pf, pe), cap 3 -> room for exactly one more
        pg = "_calibration-web-g"
        kg, cg = _dream(base, pg, variant="calib g", domain="data-dashboard")
        os.environ["OUTER_LOOP_GATE_TRIALS"] = "1"
        _check(dream.finalize_auto(base, pg, kg, session_id="approver-1")["entries"] == [cg], "a revert frees a slot in the weekly cap")
        ph = "_calibration-web-h"
        kh, _ = _dream(base, ph, variant="calib h", domain="video")
        _refused("WEEKLY_CAP", base, ph, kh)
        os.environ.pop("OUTER_LOOP_AUTO_APPROVE_PER_WEEK")
        print("    ok: digest lists approvals with live status; revert retires project + global copy and frees the cap")

        # ---------------------------------------------------------------- [6]
        print("[6] a judge demotion pauses auto-approval ...")
        _seed_project(base, "docs1", _north_star(["crit-0"]))
        ws = base / "workspace" / "docs1"
        _seed_audits(base, "docs1", 40)
        pend = [i for i in __import__("outer_loop.audit_sampler", fromlist=["x"]).pool(base) if i["verdict"] == "pass"]
        _check(len(pend) >= 16, f"{len(pend)}")
        for it in pend[:14]:
            _blind_review(ws, it["audit_id"], it["criterion"], True)
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 2 and dream.auto_paused(base) is None, f"{lv['level']} reached L2 with no pause")
        _blind_review(ws, pend[14]["audit_id"], pend[14]["criterion"], False)
        lv = authority.evaluate(base, "default")
        ps = dream.auto_paused(base)
        _check(lv["demoted"] and ps and "demoted" in ps["reason"], f"demotion must pause auto-approval: {lv['level']} {ps}")
        _refused("AUTO_PAUSED", base, ph, kh)
        os.environ["OUTER_LOOP_L7_PAUSE_AUTO_ON_DEMOTION"] = "0"
        dream.auto_resume(base)
        for it in pend[15:30]:
            _blind_review(ws, it["audit_id"], it["criterion"], True)
        authority.evaluate(base, "default")
        _check(dream.auto_paused(base) is None, "with the switch off a demotion does not pause (and nothing else did)")
        print("    ok: demotion -> paused; refused until a human resumes; switch off -> no pause")

        # ---------------------------------------------------------------- [7]
        print("[7] the work queue walks a fresh session through the whole loop ...")
        pq = "_calibration-queue"
        cases = _fixture(base, pq)
        lc.set_project_domain(base, pq, "docs")
        tcw = _split_ids(cases, "train", weak=True)
        os.environ["OUTER_LOOP_DREAM_MIN_SIGNALS_CALIB"] = str(len(tcw))
        _seed_project(base, "not-calibration", _north_star(["c0"]))
        q = calibration_work.queue(base)
        _check(pa in q["projects"] and "not-calibration" not in q["projects"] and "real-ui" not in q["projects"], f"calibration projects only: {q['projects']}")
        nxt = lambda: calibration_work.queue(base, [pq])["next"]  # noqa: E731
        a = nxt()
        _check(a["do"] == "judge_replay_prepare" and a["split"] == "train" and a["trials"] == 1, f"{a}")
        rep = judge_replay.prepare(base, pq, split="train", trials=1, policy_snapshot=a["policy_snapshot"])
        a = nxt()
        _check(a["do"] == "grade" and a["replay_id"] == rep["replay_id"] and a["pending"] == a["of"], f"{a}")
        _grade(base, pq, rep["replay_id"])
        _check(nxt()["do"] == "dream_prepare", f"{nxt()}")
        pk = dream.prepare(base, pq)
        _check(pk["status"] == "READY", f"{pk}")
        ev = [pk["packet"]["items"][0]["case_id"]]
        sub = dream.submit(base, pq, pk["key"], [{"op": "ADD", "rule": GOOD[0].rstrip(".") + " (queue walk).", "when": GOOD[1], "dimensions": ["theme"], "evidence_runs": ev}], session_id="dream-proposer")
        _check(sub["status"] == "PROPOSED", f"{sub}")
        a = nxt()
        _check(a["do"] == "dream_gate_start" and a["final"] is False and a["key"] == pk["key"], f"{a}")
        g = dream.start_gate(base, pq, pk["key"], trials=a["trials"])
        acts = calibration_work.queue(base, [pq])["actions"]
        _check([x["do"] for x in acts] == ["grade", "grade"], f"one grade action per arm: {[x['do'] for x in acts]}")
        _grade(base, pq, g["base"]["replay_id"])
        _check([x["do"] for x in calibration_work.queue(base, [pq])["actions"]] == ["grade"], "only the candidate arm is left to grade")
        _grade(base, pq, g["cand"]["replay_id"])
        a = nxt()
        _check(a["do"] == "dream_gate_conclude" and a["final"] is False, f"{a}")
        dream.conclude_gate(base, pq, pk["key"])
        a = nxt()
        _check(a["do"] == "dream_gate_start" and a["final"] is True, f"{a}")
        g = dream.start_gate(base, pq, pk["key"], trials=a["trials"], final=True)
        _grade(base, pq, g["base"]["replay_id"])
        _grade(base, pq, g["cand"]["replay_id"])
        a = nxt()
        _check(a["do"] == "dream_gate_conclude" and a["final"] is True, f"{a}")
        dream.conclude_gate(base, pq, pk["key"], final=True)
        a = nxt()
        _check(a["do"] == "dream_finalize_auto" and a["proposer_session"] == "dream-proposer", f"{a}")
        os.environ["OUTER_LOOP_AUTO_APPROVE_PER_WEEK"] = "20"
        dream.finalize_auto(base, pq, pk["key"], session_id="approver-q")
        a = nxt()
        _check(a["do"] == "judge_replay_prepare", f"lessons changed, so the judge is re-measured: {a}")
        print("    ok: prepare train -> grade -> dream -> gate select -> grade x2 -> conclude -> gate test -> grade x2 -> conclude -> approve -> re-measure")

        print("\nPASS: dream auto-approval -- 10 refusal codes, narrow success path, probation kept, promotion waiver scoped, digest/revert/cap, demotion pause, work queue")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        import traceback

        traceback.print_exc()
        return 1
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
