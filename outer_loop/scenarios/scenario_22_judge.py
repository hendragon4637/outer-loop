"""
Scenario 22 (Level 7, Gate 1): measuring the judge.

No LLM and no network. A scripted stand-in plays the Desktop judge through
the same task protocol the real one uses (replay-prepare -> next -> submit ->
score), so everything outer_loop owns is proven; whether the live Desktop
judge actually clears the bar is an operational question this cannot answer.

  [1]  judge_metrics against hand-computed values (kappa 0.468085, Wilson
       interval, pass^k, TPR/TNR with unknown counted as a miss).
  [2]  An `unknown` verdict never passes: EvaluationFinding normalisation, a
       verdict-only cloud submission through a real audit, the audit score
       reports it separately, an Observation says "could not be judged".
  [3]  golden_runner counts a candidate `unknown` as a disagreement.
  [4]  Splits: 20/40/40 stratified, frozen -- adding cases never moves an
       existing case; only `train` is policy-retrievable.
  [5]  Labels: provisional -> double -> conflict -> adjudicated; 20 -> 40
       milestone counts only trusted items; inter- and intra-rater kappa;
       the queue puts conflicts first.
  [6]  Versioned judge prompts: seed v1, candidate accepted only on a real
       select-split gain, rejected edits are recorded and not retried.
  [7]  Replay protocol: tasks never leak the human label; a perfect judge
       passes the gate; a noisy/inconsistent one fails it with named
       reasons and a pass^3 below pass^1; partial and duplicate submissions
       are refused.
  [8]  Hold-out rounds: three consecutive passing `test` rounds are the exit;
       a failing round resets the streak; re-scoring is idempotent.

Run:  python -m outer_loop.scenarios.scenario_22_judge
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from .. import (
    backlog_graph, git_ops, golden_labels, golden_runner, judge_metrics as jm, judge_prompts, judge_replay,
    northstar_graph, policy_repo, status as status_mod,
)
from ..state import EvaluationFinding
from .scenario_20_cloud_findings_audit import _north_star, _seed_project


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _find_keys(obj, banned: set[str]) -> list[str]:
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in banned:
                hits.append(k)
            hits += _find_keys(v, banned)
    elif isinstance(obj, list):
        for v in obj:
            hits += _find_keys(v, banned)
    return hits


def _h(*parts) -> int:
    return int(hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest(), 16)


def main() -> int:
    print(f"\n{'=' * 72}\nGate 1: measuring the judge\n{'=' * 72}")
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario22-"))
    base = tmp / "home"
    try:
        # ---------------------------------------------------------------- [1]
        print("[1] metrics match hand-computed values ...")
        pairs = [(True, True)] * 10 + [(False, False)] * 5 + [(True, False)] * 3 + [(False, True)] * 2
        k = jm.kappa(pairs)
        _check(abs(k["kappa"] - 0.468085) < 1e-6, f"kappa {k['kappa']}")
        _check(k["kappa_ci"][0] < k["kappa"] < k["kappa_ci"][1], f"CI {k['kappa_ci']} should bracket kappa")
        _check(jm.kappa(pairs)["kappa_ci"] == k["kappa_ci"], "bootstrap must be deterministic for a fixed seed")
        r = jm.rates(pairs)
        _check(abs(r["tpr"] - 10 / 13) < 1e-9 and abs(r["tnr"] - 5 / 7) < 1e-9, f"{r}")
        ru = jm.rates(pairs + [(True, "unknown"), (False, None)])
        _check(abs(ru["tpr"] - 10 / 14) < 1e-9 and abs(ru["tnr"] - 5 / 8) < 1e-9 and ru["unknown"] == 2, f"unknown as miss: {ru}")
        _check(abs(jm.rates(pairs + [(True, "unknown")], unknown="exclude")["tpr"] - 10 / 13) < 1e-9, "exclude mode")
        lo, hi = jm.wilson_interval(8, 10)
        _check(abs(lo - 0.4902) < 1e-3 and abs(hi - 0.9433) < 1e-3, f"wilson {lo},{hi}")
        t = {"A": [True] * 3, "B": [True, False, True], "C": [False] * 3}
        got = [round(jm.pass_hat_k(t, kk), 4) for kk in (1, 2, 3)]
        _check(got == [0.5556, 0.4444, 0.3333], f"pass^k {got}")
        _check(jm.pass_hat_k({"A": [True]}, 3) is None, "pass^3 needs >= 3 trials")
        _check(jm.rounds_gate([{"ok": False}, {"ok": True}, {"ok": True}])["ok"] is False, "2 passes is not 3")
        print("    ok: kappa, CI, TPR/TNR (unknown = miss), Wilson, pass^k, rounds all match")

        # ---------------------------------------------------------------- [2]
        print("[2] `unknown` never passes ...")
        f = EvaluationFinding(**{"acceptance_criterion_id": "c", "persona_id": "p", "grading_provider": "g", "pass": True, "reason": "r", "verdict": "unknown"})
        _check(f.passed is False and f.verdict == "unknown", "unknown must force pass False")
        old = EvaluationFinding(**{"acceptance_criterion_id": "c", "persona_id": "p", "grading_provider": "g", "pass": True, "reason": "r"})
        _check(old.verdict == "pass", "legacy finding normalises to verdict=pass")
        _seed_project(base, "proj-unk", _north_star(["ac-script", "ac-cloud"]))
        cp = northstar_graph.build_northstar_checkpointer(str(tmp / "ns.db"))
        graph = northstar_graph.build_northstar_graph(cp)
        result, config = northstar_graph.start_northstar_audit(graph, project_id="proj-unk", base_dir=base)
        plan = {"source_commit": result["__interrupt__"][0].value["source_commit"], "criteria": [
            {"check_id": "ac-script", "location": "n/a", "method": "run-script", "script": "exit 0", "verification_notes": "trivial"},
            {"check_id": "ac-cloud", "location": "n/a", "method": "use-cloud-browser", "verification_notes": "external"}]}
        northstar_graph.submit_northstar_plan(graph, config, plan)
        result = northstar_graph.submit_northstar_findings(graph, config, [{
            "acceptance_criterion_id": "ac-cloud", "verdict": "unknown", "reason": "artifact unreachable on both addresses",
            "judge_model": "claude-x", "judge_prompt_version": "v1", "policy_snapshot": "abc", "dimension": "availability", "session_id": "s-1",
        }])
        fb = {x["acceptance_criterion_id"]: x for x in result["evaluation_findings"]}
        c = fb["ac-cloud"]
        _check(c["verdict"] == "unknown" and c["pass"] is False, f"{c}")
        _check((c["judge_model"], c["judge_prompt_version"], c["policy_snapshot"], c["dimension"], c["session_id"]) == ("claude-x", "v1", "abc", "availability", "s-1"), f"provenance lost: {c}")
        _check(fb["ac-script"]["verdict"] == "pass", "script finding still passes")
        audits = status_mod.list_audits_for_project(base, "proj-unk")
        _check(audits[0]["passed"] == 1 and audits[0]["total"] == 2 and audits[0]["unknown"] == 1, f"{audits}")
        obs = backlog_graph.list_observations(base, "proj-unk")
        _check(any("could not be judged (unknown)" in o["summary"] for o in obs), f"observations: {[o['summary'] for o in obs]}")
        try:
            northstar_graph.submit_northstar_findings(graph, config, [{"acceptance_criterion_id": "ac-cloud", "reason": "x"}])
        except ValueError:
            pass
        print("    ok: unknown -> pass=False, provenance stored, audit reports 1 unknown separately, observation worded correctly")

        # ---------------------------------------------------------------- [3]
        print("[3] golden_runner: a candidate `unknown` is a disagreement ...")
        gc = {"case_id": "g1", "golden_evaluation_result": [{"acceptance_criterion_id": "x", "pass": False, "reason": ""}]}
        rep = golden_runner.score_one(gc, tmp, lambda _p: [{"acceptance_criterion_id": "x", "pass": False, "verdict": "unknown", "reason": "?"}])
        _check(rep["per_criterion"][0]["verdict_agree"] is False and rep["per_criterion"][0]["candidate_verdict"] == "unknown", f"{rep}")
        rep2 = golden_runner.score_one(gc, tmp, lambda _p: [{"acceptance_criterion_id": "x", "pass": False, "reason": "r"}])
        _check(rep2["per_criterion"][0]["verdict_agree"] is True, "legacy candidate fail vs golden fail still agrees")
        agg = golden_runner.score_cases([(gc, tmp, lambda _p: [{"acceptance_criterion_id": "x", "pass": False, "verdict": "unknown", "reason": "?"}])])
        _check(agg["unknown"] == 1, f"{agg}")
        print("    ok")

        # golden fixtures: a project with 60 audit-scope golden cases (30 pass / 30 fail)
        _seed_project(base, "proj-gold", _north_star(["c0"]))
        ws = base / "workspace" / "proj-gold"

        def add_cases(lo: int, hi: int) -> None:
            files = {}
            for i in range(lo, hi):
                cid = f"case-{i:03d}"
                files[f"golden/northstar/{cid}.json"] = git_ops.dump_json({
                    "case_id": cid, "source_commit": "deadbeef", "audit_id": f"audit-{cid}",
                    "north_star_acceptance_criterion": {"id": f"c{i}", "statement": f"criterion {i} holds"},
                    "golden_evaluation_result": [{"acceptance_criterion_id": f"c{i}", "pass": i % 2 == 0, "reason": "human said so"}],
                })
            git_ops.write_and_commit_outer_loop_files(ws, files, message="seed golden fixtures")

        add_cases(0, 60)

        # ---------------------------------------------------------------- [4]
        print("[4] splits: 20/40/40, stratified, frozen ...")
        out = golden_labels.assign_splits(base, "proj-gold")
        cs = out["counts"]
        _check(cs == {"train": 12, "select": 24, "test": 24}, f"counts {cs}")
        cases = golden_labels.load_cases(base, "proj-gold")
        for s in golden_labels.SPLITS:
            cls = [golden_labels.case_class(c) for c in cases.values() if c["split"] == s]
            _check(abs(cls.count("pass") - cls.count("fail")) <= 1, f"split {s} is not class-balanced: {cls.count('pass')}/{cls.count('fail')}")
        before = {cid: c["split"] for cid, c in cases.items()}
        _check(golden_labels.assign_splits(base, "proj-gold")["assigned"] == {}, "second call must assign nothing")
        add_cases(60, 80)
        out2 = golden_labels.assign_splits(base, "proj-gold")
        after = {cid: c["split"] for cid, c in golden_labels.load_cases(base, "proj-gold").items()}
        _check(all(after[cid] == s for cid, s in before.items()), "existing cases moved splits")
        _check(len(out2["assigned"]) == 20 and out2["counts"] == {"train": 16, "select": 32, "test": 32}, f"{out2['counts']}")
        _check(golden_labels.policy_retrievable({"split": "train"}) and not any(golden_labels.policy_retrievable({"split": s}) for s in ("select", "test", None)), "leakage rule")
        print("    ok: 12/24/24 then 16/32/32 after 20 more; nothing moved; only train is retrievable")

        # ---------------------------------------------------------------- [5]
        print("[5] labels: single -> double -> conflict -> adjudicated, milestones, kappas ...")
        cases = golden_labels.load_cases(base, "proj-gold")
        ids = sorted(cases)
        for cid in ids[:30]:
            crit = cases[cid]["golden_evaluation_result"][0]["acceptance_criterion_id"]
            truth = cases[cid]["golden_evaluation_result"][0]["pass"]
            # rater b agrees with the capture-time label, except on 2 conflicts
            disagree = cid in (ids[0], ids[1])
            r = golden_labels.add_label(base, "proj-gold", cid, crit, "rater-b", (not truth) if disagree else truth, dimension="functionality" if int(cid[-3:]) % 2 == 0 else "theme")
            _check(r["label_status"] == ("conflict" if disagree else "double"), f"{cid}: {r}")
        st = golden_labels.stats(base, "proj-gold")
        _check(st["by_status"].get("double") == 28 and st["by_status"].get("conflict") == 2 and st["trusted"] == 28, f"{st['by_status']} trusted={st['trusted']}")
        _check(st["milestone"]["next"] == 40 and st["milestone"]["remaining"] == 12, f"milestone {st['milestone']}")
        _check(st["inter_rater_n"] == 30 and st["inter_rater_kappa"] is not None and st["inter_rater_kappa"] < 1.0, f"inter {st['inter_rater_kappa']}")
        q = golden_labels.label_queue(base, "proj-gold", limit=5)
        _check([i["kind"] for i in q[:2]] == ["adjudicate", "adjudicate"] and q[2]["kind"] == "second_label", f"queue {q}")
        crit0 = cases[ids[0]]["golden_evaluation_result"][0]["acceptance_criterion_id"]
        r = golden_labels.add_label(base, "proj-gold", ids[0], crit0, "adjudicator-1", cases[ids[0]]["golden_evaluation_result"][0]["pass"])
        _check(r["label_status"] == "adjudicated", f"{r}")
        e0 = golden_labels.load_cases(base, "proj-gold")[ids[0]]["golden_evaluation_result"][0]
        _check(e0["pass"] == e0["reference_verdict"], "legacy `pass` must follow the settled reference")
        # intra-rater: rater-b relabels 10 items, flipping 2
        for j, cid in enumerate(ids[2:12]):
            e = golden_labels.load_cases(base, "proj-gold")[cid]["golden_evaluation_result"][0]
            golden_labels.add_label(base, "proj-gold", cid, e["acceptance_criterion_id"], "rater-b", (not e["pass"]) if j < 2 else e["pass"])
        st = golden_labels.stats(base, "proj-gold")
        _check(st["intra_rater_n"] == 10 and 0 < st["intra_rater_kappa"] < 1, f"intra {st['intra_rater_n']} {st['intra_rater_kappa']}")
        print("    ok: statuses, 28 trusted of 40 target, conflicts queued first, adjudication syncs `pass`, kappas computed")
        # label the rest so every case is double-labelled and resolvable
        for cid in ids:
            e = golden_labels.load_cases(base, "proj-gold")[cid]["golden_evaluation_result"][0]
            if e.get("label_status") in ("double", "adjudicated"):
                continue
            if e.get("label_status") == "conflict":
                continue
            golden_labels.add_label(base, "proj-gold", cid, e["acceptance_criterion_id"], "rater-b", e["pass"], dimension="functionality" if int(cid[-3:]) % 2 == 0 else "theme")
        e1 = golden_labels.load_cases(base, "proj-gold")[ids[1]]["golden_evaluation_result"][0]
        golden_labels.add_label(base, "proj-gold", ids[1], e1["acceptance_criterion_id"], "adjudicator-1", e1["labels"][0]["pass"])

        # ---------------------------------------------------------------- [6]
        print("[6] versioned judge prompts ...")
        v = judge_prompts.versions(base)
        _check(v["current"] == "v1" and v["versions"][0]["status"] == "current", f"{v}")
        base_text = judge_prompts.get(base)["text"]
        _check("exactly ONE acceptance criterion" in base_text and "unknown" in base_text, "seed prompt content")
        c2 = judge_prompts.register(base, base_text + "\nAlso check keyboard focus order.\n", rationale="tighten a11y")
        _check(c2["version"] == "v2" and c2["status"] == "candidate", f"{c2}")
        try:
            judge_prompts.register(base, base_text)
            raise AssertionError("duplicate prompt registered")
        except ValueError:
            pass
        baseline = {"kappa": 0.55, "tpr": 0.8, "tnr": 0.8, "unknown_rate": 0.05}
        d_bad = judge_prompts.decide(base, "v2", baseline=baseline, candidate={"kappa": 0.56, "tpr": 0.8, "tnr": 0.8, "unknown_rate": 0.05})
        _check(not d_bad["accepted"] and judge_prompts.get(base)["version"] == "v1", f"a +0.01 gain must be rejected: {d_bad}")
        _check(len(judge_prompts.rejected(base)) == 1 and judge_prompts.rejected(base)[0]["version"] == "v2", "rejection not recorded")
        try:
            judge_prompts.decide(base, "v2", baseline=baseline, candidate=baseline)
            raise AssertionError("decided an already-rejected candidate")
        except ValueError:
            pass
        c3 = judge_prompts.register(base, base_text + "\nPrefer unknown over a guess when seeding data failed.\n", rationale="reduce guessing")
        d_ok = judge_prompts.decide(base, c3["version"], baseline=baseline, candidate={"kappa": 0.66, "tpr": 0.82, "tnr": 0.8, "unknown_rate": 0.08})
        _check(d_ok["accepted"] and judge_prompts.get(base)["version"] == "v3", f"{d_ok}")
        c4 = judge_prompts.register(base, base_text + "\nBe stricter.\n")
        d_floor = judge_prompts.decide(base, c4["version"], baseline={"kappa": 0.66}, candidate={"kappa": 0.80, "tpr": 0.95, "tnr": 0.5, "unknown_rate": 0.0})
        _check(not d_floor["accepted"] and any("TNR" in r for r in d_floor["reasons"]), f"a kappa gain that breaks the TNR floor must be rejected: {d_floor}")
        _check(judge_prompts.versions(base)["current"] == "v3", "current must still be v3")
        print("    ok: v1 seeded; +0.01 kappa gain rejected and recorded; real gain accepted; a gain that breaks the TNR floor rejected")
        # ---------------------------------------------------------------- [7]
        print("[7] replay protocol ...")
        truth = {}
        for cid, case in golden_labels.load_cases(base, "proj-gold").items():
            e = case["golden_evaluation_result"][0]
            truth[(cid, e["acceptance_criterion_id"])] = e["pass"]

        def run_replay(judge, **kw):
            rep = judge_replay.prepare(base, "proj-gold", scope="audit", policy_snapshot="none", **kw)
            rid = rep["replay_id"]
            while True:
                nxt = judge_replay.next_task(base, "proj-gold", rid)
                if nxt is None:
                    break
                leaked = _find_keys(nxt, {"pass", "labels", "reference_verdict", "golden_evaluation_result", "label_status", "reason"})
                _check(not leaked, f"task leaks the human label via {leaked}")
                t = nxt["task"]
                verdict = judge(t, truth[(t["case_id"], t["criterion_id"])])
                judge_replay.submit(base, "proj-gold", rid, t["task_id"], verdict, judge_model="stand-in", session_id=t["task_id"])
            return rid

        perfect = lambda t, tr: "pass" if tr else "fail"  # noqa: E731
        rid = run_replay(perfect, split="select", trials=3, judge_prompt_version="v1")
        sc = judge_replay.score(base, "proj-gold", rid)
        o = sc["overall"]
        # the select split holds 32 cases; the ones the labelling step left in conflict have no reference verdict and are not replayed
        _n_ref = sum(1 for c in golden_labels.load_cases(base, "proj-gold").values()
                     if c.get("split") == "select" and c["golden_evaluation_result"][0].get("label_status") != "conflict")
        _check(sc["items"] == _n_ref and 28 <= _n_ref <= 32 and o["kappa"] == 1.0 and o["tpr"] == 1.0 and o["tnr"] == 1.0 and o["gate"]["ok"], f"{o['gate']} {sc['items']}")
        _check(o["pass_hat_k"]["3"] == 1.0, "perfect judge pass^3 == 1")
        _check(set(sc["by_dimension"]) == {"functionality", "theme"}, f"dims {set(sc['by_dimension'])}")
        _check(sc["judge_prompt"]["version"] == "v1" and sc["policy_snapshot"] == "none", "prompt/policy provenance not pinned on the replay")
        res0 = json.loads(next((ws / ".outer_loop" / "judge_replay" / rid / "results").glob("*.json")).read_text())
        _check(res0["judge_prompt_version"] == "v1" and res0["policy_snapshot"] == "none", f"{res0}")
        # an inconsistent, partly-unsure judge: flips ~1/4 of non-first trials, says unknown on ~1/8
        def noisy(t, tr):
            h = _h("noisy", t["task_id"])
            if h % 8 == 0:
                return "unknown"
            if t["trial"] > 1 and h % 2 == 1:
                return "fail" if tr else "pass"
            return "pass" if tr else "fail"

        rid2 = run_replay(noisy, split="select", trials=3, judge_prompt_version="v1")
        s2 = judge_replay.score(base, "proj-gold", rid2)["overall"]
        _check(not s2["gate"]["ok"], "a noisy judge must not pass the gate")
        _check(s2["pass_hat_k"]["3"] < s2["pass_hat_k"]["1"] < 1.0, f"pass^3 {s2['pass_hat_k']['3']} should be below pass^1 {s2['pass_hat_k']['1']}")
        _check(s2["unknown"] > 0 and s2["unknown_rate"] > 0, "unknowns not counted")
        _check(any(x.startswith("unknown_rate") for x in s2["gate"]["failed"]) or any(x.startswith("kappa") or x.startswith("TPR") or x.startswith("TNR") for x in s2["gate"]["failed"]), f"{s2['gate']['failed']}")
        # mild inconsistency: majority vote hides it from kappa, pass^3 does not
        def mild(t, tr):
            if t["trial"] == 3 and _h("mild", t["task_id"]) % 4 == 1:
                return "fail" if tr else "pass"
            return "pass" if tr else "fail"

        rid_m = run_replay(mild, split="select", trials=3, judge_prompt_version="v1")
        sm = judge_replay.score(base, "proj-gold", rid_m)["overall"]
        _check(sm["kappa"] == 1.0 and sm["gate"]["ok"], "majority vote should hide a single flipped trial from kappa")
        _check(sm["pass_hat_k"]["3"] < 0.95, f"pass^3 must expose the inconsistency: {sm['pass_hat_k']}")
        sm2 = judge_replay.score(base, "proj-gold", rid_m, thresh={"pass_hat_k_min": 0.95})["overall"]
        _check(not sm2["gate"]["ok"] and any(x.startswith("pass^3") for x in sm2["gate"]["failed"]), f"{sm2['gate']['failed']}")
        # incomplete / duplicate / invalid
        rep3 = judge_replay.prepare(base, "proj-gold", split="select", trials=1, judge_prompt_version="v1")
        first = judge_replay.next_task(base, "proj-gold", rep3["replay_id"])
        judge_replay.submit(base, "proj-gold", rep3["replay_id"], first["task"]["task_id"], "pass")
        for bad in (
            lambda: judge_replay.score(base, "proj-gold", rep3["replay_id"]),
            lambda: judge_replay.submit(base, "proj-gold", rep3["replay_id"], first["task"]["task_id"], "pass"),
            lambda: judge_replay.submit(base, "proj-gold", rep3["replay_id"], "nope", "pass"),
            lambda: judge_replay.submit(base, "proj-gold", rep3["replay_id"], first["task"]["task_id"], "maybe"),
        ):
            try:
                bad()
                raise AssertionError("expected a refusal")
            except (ValueError, KeyError):
                pass
        part = judge_replay.score(base, "proj-gold", rep3["replay_id"], allow_partial=True)
        _check(part["complete"] is False and part["items"] == 1, f"{part['items']}")
        print("    ok: no label leak; perfect judge passes; noisy judge fails with pass^3 < pass^1; partial/duplicate/invalid refused")

        # ---------------------------------------------------------------- [8]
        print("[8] hold-out rounds ...")
        def test_round(judge):
            r = run_replay(judge, split="test", trials=1, judge_prompt_version="v1")
            judge_replay.score(base, "proj-gold", r)
            return r
        r1 = test_round(perfect)
        _check(judge_replay.rounds_status(base, "proj-gold")["streak"] == 1, "round 1")
        judge_replay.score(base, "proj-gold", r1)  # idempotent
        _check(len(judge_replay.rounds_status(base, "proj-gold")["history"]) == 1, "re-scoring must not add a round")
        test_round(perfect)
        def awful(t, tr):
            return ("fail" if tr else "pass") if _h("awful", t["task_id"]) % 5 < 2 else ("pass" if tr else "fail")

        test_round(awful)  # fails -> resets
        st = judge_replay.rounds_status(base, "proj-gold")
        _check(st["streak"] == 0 and not st["ok"] and len(st["history"]) == 3, f"{st['streak']} {len(st['history'])}")
        for _ in range(3):
            test_round(perfect)
        st = judge_replay.rounds_status(base, "proj-gold")
        # Level 7 review C6: three re-scorings of the *same* test items are one round of evidence, not three
        _check(st["streak"] == 1 and st["repeats"] == 2 and not st["ok"], f"repeats must not count as independent rounds: {st['streak']} {st.get('repeats')}")
        os.environ["OUTER_LOOP_L7_GATE1_BOUNDS"] = "0"
        try:
            st = judge_replay.rounds_status(base, "proj-gold")
            _check(st["ok"] and st["streak"] == 3, f"legacy (bounds off) behaviour: {st['streak']}")
        finally:
            os.environ.pop("OUTER_LOOP_L7_GATE1_BOUNDS", None)
        print("    ok: noisy round reset the streak; three consecutive passing rounds = exit (three repeats of the same items count once with Level 7 bounds on)")

        print("PASS: Gate 1 judge measurement")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
