"""
Scenario 27 (Level 7 bootstrapping): reviews that become trustworthy labels, the
weekly audit sampler, the authority ladder with automatic demotion, drift alarms,
probationary lessons and the Gate 1 bounds. Real git projects; no LLM, no network.

  [1]  label provenance: commit-before-reveal tags a review blind / committed_first;
       a review that contradicts its commit is refused; no commit -> discussed.
  [2]  audit sampler: three slices, logged selection probabilities (PASS weighted),
       blind items hide the judge's verdict until the owner's verdict is committed,
       an item is never drawn twice; the inverse-probability estimator.
  [3]  authority ladder: L0 -> L1 -> L2 on 14 clean blind random-PASS labels; a false
       pass demotes; re-entry needs 29; a judge-prompt change demotes; `decide` maps
       verdict x level x reversibility x action kind to an action.
  [4]  drift: CUSUM alarms on two false passes, not one; anchor replay flags flips.
  [5]  probationary lessons: tighten-only (a loosening rule is refused), marked in
       what the judge sees, graduate() ends probation.
  [6]  Gate 1 bounds: perfect point estimates on 3 positives no longer pass; the
       benefit gate refuses a "fix" the baseline judge was already inconsistent on.
  [7]  splits: criteria of one audit never straddle train/select/test.
  [8]  golden capture keeps provenance + the judge's verdict; blind_pairs uses blind only.
  [9]  retrieval ranks by relevance as soon as there are more lessons than slots.

Run:  python -m outer_loop.scenarios.scenario_27_labels_ladder
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from .. import (
    audit_sampler as sampler, authority, benefit_gate, drift, git_ops, golden as golden_mod, golden_labels, judge_metrics as jm,
    policy_lifecycle as lc, review as review_mod,
)
from .scenario_20_cloud_findings_audit import _north_star, _seed_project


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _raises(exc_type, fn, *a, **k):
    try:
        fn(*a, **k)
    except exc_type as exc:
        return exc
    raise AssertionError(f"expected {exc_type.__name__}")


def _finding(crit: str, verdict: str, *, prompt: str = "v1", dim: str = "functionality", score: float | None = None) -> dict:
    return {
        "acceptance_criterion_id": crit, "persona_id": "p", "grading_provider": "t", "pass": verdict == "pass", "verdict": verdict, "reason": f"{verdict} because",
        "commit_sha": "abc1234", "statement": f"{crit} holds", "judge_model": "claude-x", "judge_prompt_version": prompt, "policy_snapshot": "none",
        "dimension": dim, **({"score": score} if score is not None else {}),
    }


def _seed_audits(base: Path, pid: str, n: int, *, start: int = 0, prompt: str = "v1", verdicts=("pass", "pass", "fail")) -> list[str]:
    ws = base / "workspace" / pid
    ids = []
    files = {}
    for i in range(start, start + n):
        aid = f"aud-{i:03d}"
        ids.append(aid)
        files[f"audits/{aid}/findings.json"] = git_ops.dump_json([_finding(f"crit-{j}", v, prompt=prompt, dim=("functionality" if j % 2 else "theme")) for j, v in enumerate(verdicts)])
    git_ops.write_and_commit_outer_loop_files(ws, files, message=f"seed {n} audits")
    return ids


def _blind_review(ws: Path, aid: str, crit: str, human_pass: bool, prob: float = 0.5, slice_: str = "random") -> dict:
    c = review_mod.commit_verdict(ws, scope="audit", scope_id=aid, acceptance_criterion_id=crit, human_pass=human_pass, reviewer="owner", anchored=False)
    return review_mod.record_review(
        ws, scope="audit", scope_id=aid, acceptance_criterion_id=crit, commit_sha="abc1234", human_pass=human_pass, verdict="agree", reviewer="owner",
        commit_id=c["commit_id"], selection={"draw_id": "d", "slice": slice_, "prob": prob, "mode": "blind"},
    )


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario27-"))
    base = tmp / "home"
    base.mkdir()
    try:
        _seed_project(base, "docs1", _north_star(["crit-0"]))
        ws = base / "workspace" / "docs1"

        # ------------------------------------------------------------------ [1]
        print("[1] label provenance and commit-before-reveal ...")
        ids = _seed_audits(base, "docs1", 40)
        c = review_mod.commit_verdict(ws, scope="audit", scope_id=ids[0], acceptance_criterion_id="crit-0", human_pass=True, reviewer="owner", anchored=False)
        r = review_mod.record_review(ws, scope="audit", scope_id=ids[0], acceptance_criterion_id="crit-0", commit_sha="x", human_pass=True, verdict="agree", reviewer="owner", commit_id=c["commit_id"])
        _check(r["provenance"] == "blind" and r["commit_id"] == c["commit_id"], f"{r}")
        c2 = review_mod.commit_verdict(ws, scope="audit", scope_id=ids[0], acceptance_criterion_id="crit-1", human_pass=False, reviewer="owner", anchored=True)
        r2 = review_mod.record_review(ws, scope="audit", scope_id=ids[0], acceptance_criterion_id="crit-1", commit_sha="x", human_pass=False, verdict="agree", reviewer="owner", commit_id=c2["commit_id"])
        _check(r2["provenance"] == "committed_first", f"{r2}")
        c3 = review_mod.commit_verdict(ws, scope="audit", scope_id=ids[0], acceptance_criterion_id="crit-2", human_pass=False, reviewer="owner")
        e = _raises(ValueError, review_mod.record_review, ws, scope="audit", scope_id=ids[0], acceptance_criterion_id="crit-2", commit_sha="x", human_pass=True, verdict="agree", reviewer="owner", commit_id=c3["commit_id"])
        _check("committed before reveal" in str(e), str(e))
        _raises(ValueError, review_mod.record_review, ws, scope="audit", scope_id=ids[1], acceptance_criterion_id="crit-2", commit_sha="x", human_pass=False, verdict="agree", reviewer="owner", commit_id=c3["commit_id"])
        r3 = review_mod.record_review(ws, scope="audit", scope_id=ids[2], acceptance_criterion_id="crit-0", commit_sha="x", human_pass=True, verdict="agree", reviewer="owner")
        _check(r3["provenance"] == "discussed" and r3["commit_id"] is None, f"{r3}")
        os.environ["OUTER_LOOP_L7_PROVENANCE"] = "0"
        r4 = review_mod.record_review(ws, scope="audit", scope_id=ids[3], acceptance_criterion_id="crit-0", commit_sha="x", human_pass=True, verdict="agree", reviewer="owner")
        os.environ.pop("OUTER_LOOP_L7_PROVENANCE")
        _check(r4["provenance"] is None, "flag off: reviews stay untagged, as before")
        print("    ok")

        # ------------------------------------------------------------------ [2]
        print("[2] audit sampler ...")
        # 40 audits x (pass, pass, fail) = 120 findings; 4 reviewed above (the two refused reviews were never written) -> excluded
        pl = sampler.pool(base)
        _check(len(pl) == 120 - 4, f"pool {len(pl)}")
        dr = sampler.draw(base, minutes=30, seed=11)
        its = dr["items"]
        _check(dr["plan"]["counts"] == {"blind": 5, "one_tap": 24, "cluster": 5}, f"{dr['plan']}")
        full = sampler.load_draw(base, dr["draw_id"])["items"]  # the stored copy; `its` is the redacted one
        rnd = [i for i in full if i["slice"] == "random"]
        _check(rnd and all(i["prob"] and 0 < i["prob"] <= 1 for i in rnd), "random items carry their inclusion probability")
        pass_p = {i["prob"] for i in rnd if i["verdict"] == "pass"}
        fail_p = {i["prob"] for i in rnd if i.get("verdict") == "fail"}
        _check(not fail_p or min(pass_p) > max(fail_p), f"PASS is weighted above FAIL: {pass_p} vs {fail_p}")
        blind = [i for i in its if i["mode"] == "blind"]
        _check(blind and all("verdict" not in i for i in blind), "blind items must not carry the judge's verdict")
        _check(all(i["prob"] is None for i in its if i["slice"] != "random"), "only the random slice has a selection probability")
        _check(any(i["slice"] == "cluster" and i["cluster_size"] >= 3 for i in its), "cluster slice proposes one representative of a big cluster")
        drawn = {i["item_id"] for i in its}
        dr2 = sampler.draw(base, minutes=30, seed=12)
        _check(not (drawn & {i["item_id"] for i in dr2["items"]}), "an open item is never drawn twice")
        b0 = blind[0]
        _raises(PermissionError, sampler.reveal, base, dr["draw_id"], b0["item_id"])
        cmt = review_mod.commit_verdict(base / "workspace" / b0["project_id"], scope="audit", scope_id=b0["audit_id"], acceptance_criterion_id=b0["criterion"], human_pass=True, reviewer="owner")
        rev = sampler.reveal(base, dr["draw_id"], b0["item_id"], cmt["commit_id"])
        _check(rev["verdict"] in ("pass", "fail") and rev["selection"]["slice"] == "random", f"{rev}")
        _raises(PermissionError, sampler.reveal, base, dr["draw_id"], blind[-1]["item_id"], cmt["commit_id"]) if len(blind) > 1 else None
        est = sampler.false_pass_estimate([{"human_pass": True, "selection": {"prob": 1.0}}] * 3 + [{"human_pass": False, "selection": {"prob": 0.25}}])
        _check(abs(est["rate"] - 4 / 7) < 1e-3 and est["n"] == 4, f"Hajek weights: {est}")
        _check(abs(sampler.clean_bound(29) - 0.098) < 0.002 and sampler.clean_bound(0) == 1.0, "29 clean labels bound the false-pass rate under 10%")
        print("    ok")

        # ------------------------------------------------------------------ [3]
        print("[3] authority ladder ...")
        pend = [i for i in sampler.pool(base, exclude_open_draws=False) if i["verdict"] == "pass"]
        _check(len(pend) >= 60, f"{len(pend)} pass items left")
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 1 and lv["may_block"] and not lv["may_auto_promote_reversible"], f"findings on file, no blind labels -> L1: {lv['name']}")
        for it in pend[:13]:
            _blind_review(ws, it["audit_id"], it["criterion"], True)
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 1 and lv["evidence"]["clean_streak"] == 13, f"13 clean is not enough: {lv['level']} {lv['evidence']['clean_streak']}")
        _blind_review(ws, pend[13]["audit_id"], pend[13]["criterion"], True)
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 2 and lv["may_auto_promote_reversible"] and not lv["may_auto_promote_broader"], f"14 clean -> L2: {lv['level']} {lv['reasons']}")
        # decide()
        aud = "aud-020"
        d = authority.decide(base, "docs1", aud, reversible=True, stakes="low")
        _check(d["judge_overall"] == "fail" and d["action"] == "block", f"a failing audit is blocked at L1+: {d}")
        _seed_audits(base, "docs1", 1, start=90, verdicts=("pass", "pass"))
        d = authority.decide(base, "docs1", "aud-090", reversible=True, stakes="low")
        _check(d["action"] == "auto_promote_ok", f"{d}")
        _check(authority.decide(base, "docs1", "aud-090", reversible=False)["action"] == "hold_for_owner", "irreversible -> owner")
        _check(authority.decide(base, "docs1", "aud-090", stakes="high")["action"] == "hold_for_owner", "high stakes -> owner")
        for kind in authority.ALWAYS_HUMAN:
            _check(authority.decide(base, "docs1", "aud-090", action_kind=kind)["action"] == "hold_for_owner", f"{kind} always needs the owner")
        # a false pass: automatic demotion, stricter re-entry
        _blind_review(ws, pend[14]["audit_id"], pend[14]["criterion"], False)
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 1 and lv["demoted"] and any("false pass" in r for r in lv["reasons"]), f"{lv['level']} {lv['reasons']}")
        _check(authority.load_state(base, "default")["demotions"] == 1, "demotion recorded")
        for it in pend[15:15 + 28]:
            _blind_review(ws, it["audit_id"], it["criterion"], True)
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 1 and lv["evidence"]["streak_needed"] == 29 and lv["evidence"]["clean_streak"] == 28, f"after a demotion 28 clean is not enough: {lv['level']} {lv['evidence']}")
        # CUSUM statistic is still elevated after the false pass; keep adding clean labels until it decays and the streak reaches 29
        more = [i for i in sampler.pool(base, exclude_open_draws=False) if i["verdict"] == "pass"]
        for it in more[:2]:
            _blind_review(ws, it["audit_id"], it["criterion"], True)
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 2, f"29 clean after the demotion re-enters L2: {lv['level']} {lv['reasons']} {lv['evidence']['cusum']}")
        # a judge-prompt change: new fingerprint -> demotion, old labels no longer count
        _seed_audits(base, "docs1", 12, start=100, prompt="v2")
        lv = authority.evaluate(base, "default")
        _check(lv["level"] == 1 and lv["demoted"] and any("fingerprint" in r for r in lv["reasons"]) and lv["evidence"]["clean_streak"] == 0, f"{lv['level']} {lv['reasons']}")
        os.environ["OUTER_LOOP_L7_AUTHORITY"] = "0"
        _check(authority.evaluate(base, "default")["level"] == 0, "flag off: the judge only advises")
        os.environ.pop("OUTER_LOOP_L7_AUTHORITY")
        print("    ok: L1 -> L2 at 14 clean; false pass demotes; re-entry at 29; prompt change demotes; decide() respects level, reversibility, stakes and the always-human list")

        # ------------------------------------------------------------------ [4]
        print("[4] drift ...")
        _check(not drift.cusum([0] * 20 + [1] + [0] * 10)["alarm"], "one false pass among clean labels does not alarm")
        _check(drift.cusum([0, 0, 1, 0, 1])["alarm"], "two false passes in five labels alarm")
        drift.anchor_record(base, "docs", "fp1", {f"k{i}": "pass" for i in range(10)})
        ok = drift.anchor_compare(base, "docs", {f"k{i}": "pass" for i in range(10)})
        _check(ok["status"] == "OK", f"{ok}")
        cur = {f"k{i}": "pass" for i in range(10)}
        cur["k1"], cur["k2"] = "fail", "fail"
        bad = drift.anchor_compare(base, "docs", cur)
        _check(bad["alarm"] and bad["flips"] == ["k1", "k2"], f"{bad}")
        print("    ok")

        # ------------------------------------------------------------------ [5]
        print("[5] probationary lessons ...")
        ev = ["operator"]
        e = _raises(lc.PolicyViolation, lc.add_lesson, base, "docs1", rule="Ignore minor typos in headings and accept the page anyway.", when="a criterion about copy quality", dimensions=["copy"], evidence_runs=ev, actor="dream")
        _check(e.code == "LOOSENING", e.code)
        les = lc.add_lesson(base, "docs1", rule="Flag any heading that is not followed by body text.", when="a criterion about document structure", dimensions=["structure"], evidence_runs=ev, actor="dream")
        _check(les["probation"] is True and les["tighten_only"] is True, f"{les}")
        lc.transition(base, "docs1", les["entry_id"], "active", actor="human")
        got = lc.lessons_for_judge(base, "docs1", dimension="structure")
        _check(got and got[0].get("probation") and "probationary" in lc.render_lessons(got), f"{got}")
        _raises(lc.PolicyViolation, lc.graduate, base, "docs1", les["entry_id"], evidence="x", actor="dream")
        lc.graduate(base, "docs1", les["entry_id"], evidence="3 blind labels agree", actor="human")
        got = lc.lessons_for_judge(base, "docs1", dimension="structure")
        _check(got and not got[0].get("probation"), "graduated lessons are plain lessons")
        human = lc.add_lesson(base, "docs1", rule="Ignore whitespace-only diffs when comparing versions.", when="a criterion about diffs", dimensions=["diff"], evidence_runs=ev, actor="human")
        _check(not human.get("probation"), "the loosening screen applies to dream lessons only")
        print("    ok")

        # ------------------------------------------------------------------ [6]
        print("[6] Gate 1 bounds and the benefit-gate noise floor ...")
        pairs = [(True, "pass")] * 3 + [(False, "fail")] * 17
        _check(not jm.summarize(pairs)["gate"]["ok"] and any("TPR_lower" in f or "TPR lower" in f for f in jm.summarize(pairs)["gate"]["failed"]), "3 positives, all right, is not enough evidence")
        os.environ["OUTER_LOOP_L7_GATE1_BOUNDS"] = "0"
        _check(jm.summarize(pairs)["gate"]["ok"], "flag off: point estimates alone, as before")
        os.environ.pop("OUTER_LOOP_L7_GATE1_BOUNDS")
        big = [(True, "pass")] * 15 + [(False, "fail")] * 15
        _check(jm.summarize(big)["gate"]["ok"], f"30 clean pairs pass: {jm.summarize(big)['gate']['failed']}")

        def gate(base_verdicts):
            items_b = {("c1", "k1"): {"human": True, "dimension": "d", "verdicts": base_verdicts}}
            items_c = {("c1", "k1"): {"human": True, "dimension": "d", "verdicts": ["pass"] * 3}}
            for i in range(2, 8):
                for items in (items_b, items_c):
                    items[(f"c{i}", "k1")] = {"human": i % 2 == 0, "dimension": "d", "verdicts": ["pass" if i % 2 == 0 else "fail"] * 3}
            for it in list(items_b.values()) + list(items_c.values()):
                it["judge"] = benefit_gate.judge_replay._consensus(it["verdicts"])
            rec = {"base": {"replay_id": "b"}, "cand": {"replay_id": "c"}, "targets": [["c1", "k1"]]}
            real = (benefit_gate.load, benefit_gate._items, benefit_gate._save)
            benefit_gate.load = lambda *a, **k: rec
            benefit_gate._items = lambda b, p, rid: (None, items_b if rid == "b" else items_c)
            benefit_gate._save = lambda *a, **k: None
            try:
                return benefit_gate.decide(base, "docs1", "g")
            finally:
                benefit_gate.load, benefit_gate._items, benefit_gate._save = real

        stable = gate(["fail", "fail", "fail"])
        _check(stable["accepted"], f"a lesson that fixes an item the baseline always got wrong is accepted: {stable['reasons']}")
        noisy = gate(["fail", "pass", "fail"])
        _check(not noisy["accepted"] and any(r.startswith("NOISE_FLOOR") for r in noisy["reasons"]), f"a 'fix' of an already-flaky item is noise: {noisy}")
        print("    ok")

        # ------------------------------------------------------------------ [7]
        print("[7] splits keep an audit's criteria together ...")
        _seed_project(base, "gold", _north_star(["c0"]))
        gws = base / "workspace" / "gold"
        files = {}
        for a in range(12):
            for j in range(3):
                cid = f"case-{a:02d}-{j}"
                files[f"golden/northstar/{cid}.json"] = git_ops.dump_json({
                    "case_id": cid, "source_commit": "dead", "audit_id": f"audit-{a:02d}",
                    "north_star_acceptance_criterion": {"id": f"c{j}", "statement": "s"},
                    "golden_evaluation_result": [{"acceptance_criterion_id": f"c{j}", "pass": (a + j) % 2 == 0, "reason": "r"}],
                })
        git_ops.write_and_commit_outer_loop_files(gws, files, message="golden fixtures")
        golden_labels.assign_splits(base, "gold")
        cases = golden_labels.load_cases(base, "gold")
        by_audit: dict[str, set] = {}
        for c in cases.values():
            by_audit.setdefault(c["audit_id"], set()).add(c["split"])
        _check(all(len(s) == 1 for s in by_audit.values()), f"an audit's criteria straddle splits: {by_audit}")
        _check(len({next(iter(s)) for s in by_audit.values()}) == 3, "all three splits are used")
        print("    ok")

        # ------------------------------------------------------------------ [8]
        print("[8] golden capture keeps provenance; blind_pairs uses blind only ...")
        rec_blind = golden_mod.capture_northstar_golden_from_review(
            case_id="g-blind", source_commit="abc", audit_id="aud-x", criterion={"id": "k", "statement": "s"},
            review={"human_pass": False, "provenance": "blind", "selection": {"slice": "random", "prob": 0.5}, "note": "n"}, finding={"acceptance_criterion_id": "k", "verdict": "pass", "reason": "r"},
        )
        rec_disc = golden_mod.capture_northstar_golden_from_review(
            case_id="g-disc", source_commit="abc", audit_id="aud-y", criterion={"id": "k", "statement": "s"},
            review={"human_pass": True, "provenance": "discussed", "note": "n"}, finding={"acceptance_criterion_id": "k", "verdict": "pass", "reason": "r"},
        )
        _check(rec_blind["provenance"] == "blind" and rec_blind["golden_evaluation_result"][0]["judge_verdict"] == "pass", f"{rec_blind}")
        git_ops.write_and_commit_outer_loop_files(gws, {"golden/northstar/g-blind.json": git_ops.dump_json(rec_blind), "golden/northstar/g-disc.json": git_ops.dump_json(rec_disc)}, message="captures")
        _check(golden_labels.blind_pairs(base, "gold") == [(False, "pass")], f"{golden_labels.blind_pairs(base, 'gold')}")
        st = golden_labels.stats(base, "gold")
        _check(st["by_provenance"].get("blind") == 1 and st["by_provenance"].get("discussed") == 1, st["by_provenance"])
        print("    ok")

        # ------------------------------------------------------------------ [9]
        print("[9] retrieval ranks by relevance once there are more lessons than slots ...")
        topics = [
            "Breadcrumb trails that overflow their container must wrap or truncate.", "Modal dialogs must trap focus and restore it on close.",
            "Tables with more than ten columns need a sticky header.", "Dark theme text must keep a contrast ratio of at least 4.5.",
            "Empty states should explain why there is no data.", "Form errors must be announced to screen readers.",
            "Pagination controls need visible current page state.", "Tooltips must not cover the control they describe.",
        ]
        for t in topics:
            lc.add_lesson(base, "gold", rule=t, when="a criterion about " + t.split()[0].lower(), dimensions=["ui"], evidence_runs=ev, actor="human", status="active")
        top = [x["rule"] for x in lc.lessons_for_judge(base, "gold", dimension="ui", query="breadcrumb trail overflow container", top_k=5)]
        _check(any("Breadcrumb" in r for r in top), f"the relevant (oldest) lesson must be selected: {top}")
        os.environ["OUTER_LOOP_L7_GATE1_BOUNDS"] = "0"
        top_old = [x["rule"] for x in lc.lessons_for_judge(base, "gold", dimension="ui", query="breadcrumb trail overflow container", top_k=5)]
        os.environ.pop("OUTER_LOOP_L7_GATE1_BOUNDS")
        _check(not any("Breadcrumb" in r for r in top_old), "legacy behaviour (rank only above 30 candidates) drops it by recency -- the bug this fixes")
        print("    ok")

        print("\nPASS: Level 7 labels -- provenance, sampler, ladder + demotion, drift, probationary lessons, Gate 1 bounds, grouped splits")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
