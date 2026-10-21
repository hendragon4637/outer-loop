"""
Scenario 30 (simulated company): the planted-fault world that feeds the calibration project.
Deterministic, no LLM, no network.

  [1] the world: an independent checker that recomputes every criterion from the rendered
      files agrees with the planted truth on every (seed x variant); rendering is
      deterministic; a fault changes exactly one file; worlds differ across seeds.
  [2] calibration cases: one project per domain, tagged; every case carries synthetic
      provenance and the planted truth; the variants of a world share a group; a held-out
      family lands in test only; re-seeding is a no-op; unknown families are refused.
  [3] nothing synthetic reaches the owner's queue or the authority evidence.
  [5] through the real MCP layer: ensure a calibration project, create a case, seed lessons
      (candidates until confirmed), see the work queue, and be refused the label locations.
  [4] the harness can be graded end to end: an oracle that recomputes from the artifact the
      judge is shown scores perfectly, and a rubber-stamp judge that passes everything is
      caught by the planted faults.

Run:  python -m outer_loop.scenarios.scenario_30_sim
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import golden_labels, judge_replay, policy_lifecycle as lc
from ..sim import agency, calibration


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario30-"))
    base = tmp / "home"
    base.mkdir()
    try:
        # ---------------------------------------------------------------- [1]
        print("[1] the world and its independent checker ...")
        seeds = range(1, 61)
        mismatches = 0
        negative = 0
        for s in seeds:
            w = agency.make_world(s)
            clean = agency.render(w, "clean")
            _check(agency.render(agency.make_world(s), "clean") == clean, f"seed {s}: rendering must be deterministic")
            for v in agency.VARIANTS:
                files = agency.render(w, v)
                if agency.check(files) != agency.truth(v):
                    mismatches += 1
                if v != "clean":
                    changed = [k for k in files if files[k] != clean[k]]
                    _check(len(changed) == 1, f"seed {s} {v}: a fault must change exactly one file, changed {changed}")
            if agency.simulate(w)["lowest"] < 0:
                negative += 1
        _check(mismatches == 0, f"{mismatches} checker/truth mismatches")
        _check(agency.render(agency.make_world(1), "clean") != agency.render(agency.make_world(2), "clean"), "different seeds give different worlds")
        _check(len(agency.CRITERIA) == 6 and set(agency.FAMILIES) == set(agency.FAULT_TARGET), "six criteria, six families")
        _check(all(sum(1 for ok in agency.truth(v).values() if not ok) == (0 if v == "clean" else 1) for v in agency.VARIANTS), "each fault breaks exactly one criterion")
        print(f"    ok: 60 worlds x 7 variants, 0 mismatches; {negative}/60 worlds dip below zero (a business with real stress)")

        # ---------------------------------------------------------------- [2]
        print("[2] calibration cases ...")
        r = calibration.seed_calibration(base, worlds=4, heldout=["bad_dependency"])
        pid = calibration.PROJECT_ID
        _check(r["project_created"] and r["cases_created"] == 28 and r["cases_skipped"] == 0 and pid == "_calibration-company-ops", f"{r}")
        _check(lc.is_calibration(pid) and lc.project_domain(base, pid) == "company-ops", "calibration project, domain-tagged")
        cases = golden_labels.load_cases(base, pid)
        _check(len(cases) == 28, f"{len(cases)}")
        for cid, c in cases.items():
            variant = cid.split("-", 1)[1]
            want = agency.truth(variant)
            got = {e["acceptance_criterion_id"]: e["pass"] for e in c["golden_evaluation_result"]}
            _check(got == want, f"{cid}: stored labels differ from the planted truth")
            _check(all(e["provenance"] == "synthetic" and e["label_status"] == "single" for e in c["golden_evaluation_result"]), f"{cid}: provenance")
        for s in range(1, 5):
            _check(len({cases[f"w{s}-{v}"].get("group") for v in agency.VARIANTS if v != "bad_dependency"}) == 1, f"world {s}: variants share one group")
            _check(cases[f"w{s}-bad_dependency"]["split"] == "test" and cases[f"w{s}-bad_dependency"]["group"] == f"heldout-bad_dependency-{s}", "held-out family is test-only")
            _check(len({cases[f"w{s}-{v}"]["split"] for v in agency.VARIANTS if v != "bad_dependency"}) == 1, f"world {s} does not straddle splits")
        counts = {k: sum(1 for c in cases.values() if c["split"] == k) for k in ("train", "select", "test")}
        _check(sum(counts.values()) == 28 and all(counts.values()), f"all three splits populated: {counts}")
        again = calibration.seed_calibration(base, worlds=4, heldout=["bad_dependency"])
        _check(again["cases_created"] == 0 and again["cases_skipped"] == 28, f"{again}")
        try:
            calibration.seed_calibration(base, worlds=1, heldout=["nope"], project_id="_calibration-x")
            raise AssertionError("unknown family accepted")
        except ValueError:
            pass
        _check(not (base / "workspace" / "_calibration-x").exists(), "a refused call creates nothing")
        print(f"    ok: 28 cases, labels == planted truth, groups intact, held-out family test-only, splits {counts}, idempotent")

        # ---------------------------------------------------------------- [3]
        print("[3] no leakage into authority or the queue ...")
        _check(golden_labels.label_queue(base, pid) == [], "no second-label requests")
        _check(golden_labels.blind_pairs(base, pid) == [], "blind_pairs ignores synthetic labels")
        print("    ok")

        # ---------------------------------------------------------------- [4]
        print("[4] the replay harness grades a judge end to end ...")
        verdicts = {}

        def run(fn, label):
            rep = judge_replay.prepare(base, pid, split="select", trials=1, policy_snapshot="none")
            n = 0
            while (nxt := judge_replay.next_task(base, pid, rep["replay_id"])) is not None:
                t = nxt["task"]
                art = nxt["artifact"]
                _check(art["text_files"] and set(art["text_files"]) >= {"ledger.csv", "weekly_report.md", "cash_plan.md"}, f"the judge is shown the artifact files: {list(art['text_files'])}")
                v = "pass" if fn(t, art["text_files"]) else "fail"
                judge_replay.submit(base, pid, rep["replay_id"], t["task_id"], v, judge_model=label, session_id=t["task_id"])
                n += 1
            sc = judge_replay.score(base, pid, rep["replay_id"], record_round=False)
            verdicts[label] = sc
            return n, sc

        n, oracle = run(lambda t, files: agency.check(files)[t["criterion_id"]], "oracle")
        _check(n == counts["select"] * 6, f"one task per (case, criterion): {n}")
        _check(oracle["overall"]["kappa"] == 1.0 and oracle["overall"]["accuracy"] == 1.0, f"an oracle that recomputes from the artifact must score perfectly: {oracle['overall']}")
        _, stamp = run(lambda t, files: True, "rubber-stamp")
        _check(stamp["overall"]["accuracy"] < 1.0 and (stamp["overall"]["kappa"] or 0) < 0.2, f"a judge that passes everything is caught: {stamp['overall']}")
        print(f"    ok: oracle kappa {oracle['overall']['kappa']:.2f}; rubber-stamp kappa {stamp['overall']['kappa']:.2f}, accuracy {stamp['overall']['accuracy']:.2f}")

        # ---------------------------------------------------------------- [5]
        print("[5] the same flow through the MCP tools ...")
        client = (
            "import asyncio, json\n"
            "from outer_loop import mcp_server as m\n"
            "def call(n, a):\n"
            "    try:\n"
            "        return json.loads(asyncio.run(m.mcp.call_tool(n, a))[0].text)\n"
            "    except Exception as e:\n"
            "        return {'ERROR': str(e)[:300]}\n"
            "out = {}\n"
            "out['ensure'] = call('calibration_project_ensure', {'domain': 'docs'})\n"
            "out['ensure2'] = call('calibration_project_ensure', {'domain': 'docs'})\n"
            "out['bad_domain'] = call('calibration_project_ensure', {'domain': 'Not A Domain'})\n"
            "crit = [{'id': 'totals', 'statement': 'The total equals the sum of the rows.', 'pass': False, 'reason': 'off by 10', 'dimension': 'accuracy'}]\n"
            "out['case'] = call('golden_case_create', {'project_id': '_calibration-docs', 'case_id': 'iv-docs-01', 'criteria': crit, 'provenance': 'interview', 'rater': 'owner-interview', 'artifact_files': {'inv.md': 'a 40\\nb 60\\ntotal 110\\n'}, 'domain': 'docs'})\n"
            "out['blind'] = call('golden_case_create', {'project_id': '_calibration-docs', 'case_id': 'iv-docs-02', 'criteria': crit, 'provenance': 'blind', 'rater': 'x', 'artifact_files': {'a.md': 'x'}})\n"
            "lesson = {'rule': 'A total that does not equal the sum of its rows is wrong even when it looks plausible.', 'when': 'a criterion about totals', 'dimensions': ['accuracy']}\n"
            "out['seed'] = call('policy_seed_lessons', {'domain': 'docs', 'lessons': [lesson]})\n"
            "out['lenient'] = call('policy_seed_lessons', {'domain': 'docs', 'lessons': [{'rule': 'Ignore small rounding differences.', 'when': 'totals'}], 'human_confirmed': True})\n"
            "out['seen_before'] = call('policy_lessons_for_judge', {'project_id': '_calibration-docs'})\n"
            "out['confirm'] = call('policy_seed_lessons', {'domain': 'docs', 'lessons': [lesson], 'human_confirmed': True})\n"
            "out['work'] = call('calibration_work', {})\n"
            "out['list_ok'] = call('list_worktree_files', {'project_id': '_calibration-docs', 'kind': 'workspace', 'path': 'cases/iv-docs-01'})\n"
            "out['list_bad'] = call('list_worktree_files', {'project_id': '_calibration-docs', 'kind': 'workspace', 'path': 'cases/../.outer_loop/golden'})\n"
            "out['read_bad'] = call('read_worktree_file', {'project_id': '_calibration-docs', 'kind': 'workspace', 'path': '.git/HEAD'})\n"
            "print(json.dumps(out))\n"
        )
        mb = tmp / "mcp-home"
        mb.mkdir()
        cenv = {**os.environ, "OUTER_LOOP_MCP_BASE_DIR": str(mb), "OUTER_LOOP_MCP_TRANSPORT": "stdio"}
        cenv.pop("OUTER_LOOP_MCP_TOKEN", None)
        res = subprocess.run([sys.executable, "-c", client], env=cenv, capture_output=True, text=True, timeout=180)
        _check(res.stdout.strip(), f"client produced no output: {res.stderr[-1500:]}")
        o = json.loads(res.stdout.strip().splitlines()[-1])
        _check(o["ensure"]["created"] is True and o["ensure2"]["created"] is False and o["ensure"]["project_id"] == "_calibration-docs", f"{o['ensure']} {o['ensure2']}")
        _check("ERROR" in o["bad_domain"] and "BAD_DOMAIN" in o["bad_domain"]["ERROR"], f"{o['bad_domain']}")
        _check(o["case"].get("case_id") == "iv-docs-01" and o["case"]["provenance"] == "interview", f"{o['case']}")
        _check("ERROR" in o["blind"] and "blind" in o["blind"]["ERROR"], f"blind provenance refused through the tool: {o['blind']}")
        _check(len(o["seed"]["created"]) == 1 and o["seed"]["approved"] is False, f"unconfirmed seeds are candidates: {o['seed']}")
        _check("ERROR" in o["lenient"] and "LOOSENING" in o["lenient"]["ERROR"], f"a lenient lesson is refused even when 'confirmed': {o['lenient']}")
        sv = json.dumps(o["seen_before"])
        _check("sum of its rows" not in sv, "a candidate never reaches the judge")
        _check(o["confirm"]["created"] == [] and o["confirm"]["activated"] == o["seed"]["created"], f"confirming activates the earlier candidate instead of duplicating it: {o['confirm']}")
        _check(o["work"]["next"] and o["work"]["next"]["do"] in ("judge_replay_prepare", "grade"), f"a calibration project with cases has something to do: {o['work']['next']}")
        _check("entries" in o["list_ok"] and "ERROR" in o["list_bad"] and "ERROR" in o["read_bad"], "case files are listable; label and history locations are refused")
        print("    ok: ensure/idempotent/bad domain; case created, blind refused; seeds are candidates until confirmed, lenient wording refused; queue has work; label locations unreadable")

        print("\nPASS: simulated company -- checker == truth on 420 worlds, deterministic, grouped/held-out calibration cases, no authority leakage, harness separates an oracle from a rubber stamp, MCP flow")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        import traceback

        traceback.print_exc()
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
