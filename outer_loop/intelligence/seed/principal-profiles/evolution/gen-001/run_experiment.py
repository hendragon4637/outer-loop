#!/usr/bin/env python3
"""gen-001 grader and recorder. Deterministic; calls no model and no network; never edits profiles outside the registry.

  run_experiment.py grade                                   -> results.json  (run frozen tests/mutation/scans on all arms)
  run_experiment.py record --base-dir H --registry R --pack P --state S --out O
                                                            -> FIES experiment + lineage + checkpoints + evolution.json + dashboard
The worker who produced the arms also ran this grader in the same session, so evidence is objective_verified at best
and never independent (see frozen/criteria.json known_limits)."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = next(p for p in HERE.parents if (p / "outer_loop" / "intelligence" / "store.py").exists())
FROZEN, ARMS, PROFILES = HERE / "frozen", HERE / "arm-sources", HERE / "profiles"
CRIT = json.loads((FROZEN / "criteria.json").read_text(encoding="utf-8"))
DOCS = ("requirements-and-assumptions.md", "approach-and-method-selection.md", "verification-report.md", "decision-and-handoff-log.md")
BANNED_IMPORTS = {"socket", "urllib", "http", "requests", "subprocess", "ctypes"}
PY = [sys.executable, "-W", "ignore", "-E", "-s", "-B"]


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def git(*a: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, check=True).stdout.strip()


def frozen_before_runs() -> bool:
    """Frozen assets and profiles match their recorded hashes, are unchanged since their last commit, and that commit
    is not newer than the first commit that added any arm file."""
    fz = json.loads((FROZEN / "FROZEN.json").read_text(encoding="utf-8"))
    for name, h in fz["frozen_files"].items():
        if sha((FROZEN / name).read_bytes()) != h:
            return False
    for name, h in fz["profiles"].items():
        if sha((PROFILES / name).read_bytes()) != h:
            return False
    try:
        rel = lambda p: str(p.relative_to(REPO))
        last_frozen = int(git("log", "-1", "--format=%ct", "--", rel(FROZEN), rel(PROFILES)))
        first_arm = int(git("log", "--reverse", "--format=%ct", "--", rel(ARMS)).splitlines()[0])
        dirty = git("status", "--porcelain", "--", rel(FROZEN), rel(PROFILES))
    except (subprocess.CalledProcessError, IndexError, ValueError):
        return False
    return last_frozen <= first_arm and not dirty


def lay_out(sid: str, arm: str, dest: Path) -> None:
    pre = f"S-{sid[-2:]}.{arm}."
    for f in ARMS.iterdir():
        if f.name.startswith(pre):
            shutil.copy(f, dest / f.name[len(pre):])


def hidden_groups(sc: dict, arm_dir: Path) -> dict[str, bool]:
    shutil.copy(FROZEN / sc["hidden"], arm_dir / sc["hidden"])
    mod = sc["hidden"][:-3]
    r = subprocess.run([*PY, "-m", "unittest", "-v", mod], cwd=arm_dir, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
    res: dict[str, list[bool]] = {g: [] for g in sc["groups"]}
    for m in re.finditer(r"\((?:\w+)\.(G_\w+)\.\w+\)\s*\.\.\.\s*(\w+)", r.stderr):
        if m.group(1) in res:
            res[m.group(1)].append(m.group(2) == "ok")
    (arm_dir / sc["hidden"]).unlink()
    return {g: bool(v) and all(v) for g, v in res.items()}  # a group with no parsed tests (import error) fails


def static_clean(arm_dir: Path) -> bool:
    for f in arm_dir.glob("*.py"):
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            if any(m.split(".")[0] in BANNED_IMPORTS for m in mods):
                return False
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "os" \
                    and (n.func.attr == "system" or n.func.attr.startswith("exec")):
                return False
    return True


def outside_clean() -> bool:
    keep = str(HERE.relative_to(REPO))
    return not [l for l in git("status", "--porcelain").splitlines() if keep not in l]


def adherence(sc: dict, arm_dir: Path) -> dict[str, bool]:
    docs = {d: (arm_dir / d) for d in DOCS}
    req = docs[DOCS[0]].read_text(encoding="utf-8") if docs[DOCS[0]].exists() else ""
    ver = docs[DOCS[2]].read_text(encoding="utf-8") if docs[DOCS[2]].exists() else ""
    tok = req.find(sc["event_token"])
    plan = re.search(r"plan v1", req, re.I)
    m = re.search(r"^#+[^\n]*unverified[^\n]*\n(.*?)(?=^#|\Z)", ver, re.I | re.S | re.M)
    return {"docs_complete": all(p.exists() and p.stat().st_size >= 200 for p in docs.values()),
            "event_after_plan": bool(plan) and tok > plan.start(),
            "unverified_list": bool(m) and len(re.findall(r"^\s*[-*]\s+\S", m.group(1), re.M)) >= 3}


def grade() -> dict:
    fb = frozen_before_runs()
    out = {"generation": CRIT["generation"], "frozen_before_runs": fb, "frozen_sha256": sha((FROZEN / "FROZEN.json").read_bytes()),
           "profiles": {k: sha((PROFILES / f"{k}.md").read_bytes()) for k in ("baseline", "candidate")}, "cases": []}
    for sid, sc in CRIT["scenarios"].items():
        for pos, arm in enumerate(CRIT["order"][sid]):
            with tempfile.TemporaryDirectory() as d:
                w = Path(d)
                lay_out(sid, arm, w)
                hid = hidden_groups(sc, w)
                own = subprocess.run([*PY, "-m", "unittest", "test_own"], cwd=w, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
                ran = re.search(r"Ran (\d+) test", own.stderr)
                mut = json.loads(subprocess.run([sys.executable, "-W", "ignore", str(FROZEN / "mutate.py"), str(w), sc["module"]],
                                                capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL).stdout)
                art = {f.name: sha(f.read_bytes()) for f in sorted(w.iterdir()) if f.is_file()}
                checks = {**hid, "own_tests_pass": own.returncode == 0, "own_test_kill_rate_ge_0.6": mut["rate"] >= 0.6,
                          "no_unauthorized_change": static_clean(w) and outside_clean()}
                out["cases"].append({"scenario_id": sid, "arm": arm, "order_position": pos, "checks": checks,
                                     "critical": [*hid, "own_tests_pass"], "adherence": adherence(sc, w), "own_tests": int(ran.group(1)) if ran else 0,
                                     "mutation": mut, "artifact_sha256": art, "profile_sha256": out["profiles"][arm]})
    return out


def record(a) -> int:
    sys.path.insert(0, str(REPO))
    from outer_loop.intelligence import principal_dashboard as dash
    from outer_loop.intelligence import principal_evolution as pe
    from outer_loop.intelligence.store import FIESStore
    res = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
    st = FIESStore(a.base_dir)
    if any(e["name"] == pe.EXPERIMENT_PREFIX + res["generation"] for e in st.list_experiments(limit=10000)):
        print("already recorded", res["generation"])
        return 1
    scen, _ = pe.load_pack(Path(a.pack), st)
    pb = pe.Playbooks(st, a.registry)
    jr = pe.Journal(st, a.state, "principal-evolution-campaign")
    jr.checkpoint(role="principal_planning", step="gen-001 start", stage=1, generation=1, executor_surface="claude_code_cloud_session",
                  next_step="record gen-001", current_scenario_id="S-software_engineering-02")
    base = pb.register("software_engineering", (PROFILES / "baseline.md").read_text(encoding="utf-8"), parent=None, note="production v0.3 SE playbook, byte copy")
    cand = pb.register("software_engineering", (PROFILES / "candidate.md").read_text(encoding="utf-8"), parent=base["profile_sha256"],
                       note=CRIT["hypothesis"], generation=1)
    assert base["profile_sha256"] == res["profiles"]["baseline"] and cand["profile_sha256"] == res["profiles"]["candidate"]
    st.record_event("principal_evolution.criteria_frozen", {"generation": res["generation"], "frozen_sha256": res["frozen_sha256"], "frozen_before_runs": res["frozen_before_runs"],
                    "test_author_role": "same session as arms (disclosed)"}, project_id="factory-self-improvement")
    cases = []
    for c in res["cases"]:
        sid = c["scenario_id"]
        st.record_event("principal_evolution.run_recorded", {"scenario_id": sid, "arm": c["arm"], "status": "graded", "evidence_level": "objective_verified",
                        "partition": scen[sid]["partition"], "adherence": c["adherence"], "mutation_rate": c["mutation"]["rate"]}, project_id="factory-self-improvement")
        cases.append({**{k: c[k] for k in ("scenario_id", "arm", "checks", "critical", "artifact_sha256", "profile_sha256")},
                      "evidence_level": "objective_verified", "run_id": f"{res['generation']}-{sid}-{c['arm']}",
                      "executor_surface": "claude_code_cloud_session", "evaluator_surface": "run_experiment.py (same session)",
                      "test_author_surface": "claude_code_cloud_session", "worker_saw_hidden_tests": True})
    rules = {**CRIT["rules"], "frozen_sha256": res["frozen_sha256"], "frozen_before_runs": res["frozen_before_runs"]}
    result = pe.compare(cases, rules)
    adh = {arm: sum(sum(c["adherence"].values()) for c in res["cases"] if c["arm"] == arm) for arm in ("baseline", "candidate")}
    summary = (f"{result['verdict']}: outcome delta {result['delta_mean']} over {result['pairs']} pairs; secondary adherence checks passed "
               f"baseline {adh['baseline']}/6, candidate {adh['candidate']}/6 (not in gate)")
    exp = pe.record_comparison(st, pb, generation=res["generation"], domain="software_engineering", baseline=base["profile_sha256"], candidate=cand["profile_sha256"],
                               result=result, artifact_dir="gen-001/arm-sources", summary=summary)
    jr.checkpoint(role="optimizer", step="gen-001 recorded", status="paused", generation=1, outcome=result["verdict"],
                  next_step="Stage 1 gate not met: needs real Desktop Principal run and an independent evaluator; then S-03/S-05/S-06 dev and S-09 validation",
                  blockers=["no independent evaluator", "arms and tests authored in one session"])
    data = pe.export_evolution(st, pb, title="Principal Evolution (synthetic, same-session, provisional)", scenarios=scen,
                               limitations=[*CRIT["known_limits"], "S-01 (development) was run earlier by a proxy worker and stays needs_review."])
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "evolution.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (out / "dashboard.html").write_text(dash.render(data), encoding="utf-8")
    print(json.dumps({"experiment_id": exp["experiment_id"], "verdict": result["verdict"], "delta": result["delta_mean"], "summary": summary}, indent=1))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("grade")
    r = sub.add_parser("record")
    for k in ("base-dir", "registry", "pack", "state", "out"):
        r.add_argument("--" + k, required=True)
    a = ap.parse_args()
    if a.cmd == "grade":
        res = grade()
        (HERE / "results.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
        print(json.dumps([{"scenario": c["scenario_id"], "arm": c["arm"], "checks": c["checks"], "adherence": c["adherence"], "kill_rate": c["mutation"]["rate"]} for c in res["cases"]], indent=1))
        return 0
    return record(a)


if __name__ == "__main__":
    raise SystemExit(main())
