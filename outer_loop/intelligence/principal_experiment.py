"""Generation runner for the continuation loop: freeze (commit-reveal), seal arms, grade in an isolated runtime, attest, record.

One generation = <evolution>/<gen>/ with profiles/, scenarios/, frozen/ (+ frozen/hidden/ revealed AFTER grading), arm-sources/,
FROZEN.json, ARMS.json, results.json, attestation.json, decision.json. Deterministic; calls no model and no network.

Isolation model (honest): hidden tests are committed as hashes before any arm runs and live only on the evaluator runtime until
revealed; the grader attests its runtime, the bundle it graded and the commitments it verified. The attestation is NOT signed by a
third party, so it proves hash bindings and a different runtime, not trustworthiness of the evaluator's author.
"""
from __future__ import annotations

import argparse
import ast
import json
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import principal_continuation as pc
from . import principal_evolution as pe
from .store import FIESStore, utc_now

DOCS = ("requirements-and-assumptions.md", "approach-and-method-selection.md", "verification-report.md", "decision-and-handoff-log.md")
BANNED = {"socket", "urllib", "http", "requests", "subprocess", "ctypes"}
PY = [sys.executable, "-W", "ignore", "-E", "-s", "-B"]
EXECUTOR_SURFACE, AUTHOR_SURFACE, EVAL_SURFACE = "claude_code_subagent_worker", "claude_code_parent_session", "ai_device_grader"


def sha_file(p: Path) -> str:
    return pe.sha(Path(p).read_bytes())


def runtime_fingerprint() -> dict:
    mid = Path("/etc/machine-id")
    return {"host_sha256": pe.sha(platform.node() + (mid.read_text().strip() if mid.exists() else "")), "python": platform.python_version(), "platform": platform.platform()}


def write_json(path: Path, data: dict, roots: list[Path]) -> None:
    pe._atomic_write(pc.check_write(path, roots), json.dumps(data, indent=2, sort_keys=True) + "\n")


class Gen:
    def __init__(self, gen_dir: str | Path, repo: str | Path | None = None):
        self.dir = Path(gen_dir).resolve()
        self.repo = Path(repo).resolve() if repo else next(p for p in self.dir.parents if (p / "outer_loop" / "intelligence" / "store.py").exists())
        self.frozen, self.arms, self.profiles, self.scen = self.dir / "frozen", self.dir / "arm-sources", self.dir / "profiles", self.dir / "scenarios"
        self.crit = json.loads((self.frozen / "criteria.json").read_text(encoding="utf-8"))
        self.id = self.crit["generation"]
        self.roots = [self.dir]

    def read(self, name: str) -> dict:
        return json.loads((self.dir / name).read_text(encoding="utf-8"))

    def git(self, *a: str) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *a], capture_output=True, text=True, check=True).stdout.strip()

    def frozen_files(self) -> dict[str, Path]:
        out = {}
        for d in (self.frozen, self.scen, self.profiles):
            for p in sorted(d.rglob("*")):
                if p.is_file() and "hidden" not in p.relative_to(d).parts:
                    out[str(p.relative_to(self.dir))] = p
        return out

    def shared(self) -> dict[str, Path]:
        return {k: self.dir.parent / v for k, v in self.crit.get("shared", {}).items()}


# ------------------------------------------------------------------ freeze (commit) and reveal
def freeze(g: Gen, hidden_dir: str | Path) -> dict:
    """Hash everything the experiment depends on BEFORE any arm runs. Hidden tests are committed as hashes only."""
    pc.validate_rules(g.crit["rules"])
    names = {sc["hidden"] for sc in g.crit["scenarios"].values()}
    hid = {n: sha_file(Path(hidden_dir) / n) for n in sorted(names)}
    fz = {"generation": g.id, "frozen_files": {k: sha_file(p) for k, p in g.frozen_files().items()},
          "shared_files": {k: {"path": g.crit["shared"][k], "sha256": sha_file(p)} for k, p in g.shared().items()},
          "hidden_commitments": hid, "governance_sha256": pc.GOVERNANCE_SHA, "governance_version": pc.GOVERNANCE["version"],
          "note": "hidden tests are NOT in the repository until revealed after grading; only their hashes are committed"}
    write_json(g.dir / "FROZEN.json", fz, g.roots)
    return fz


def frozen_intact(g: Gen) -> tuple[bool, list[str]]:
    """Hashes still match, governance unchanged, files untouched since their last commit, and that commit precedes the first arm commit."""
    fz, why = g.read("FROZEN.json"), []
    cur = {k: sha_file(p) for k, p in g.frozen_files().items()}
    if cur != fz["frozen_files"]:
        why.append("frozen files differ from FROZEN.json")
    for k, v in fz["shared_files"].items():
        if sha_file(g.dir.parent / v["path"]) != v["sha256"]:
            why.append(f"shared {k} differs")
    if fz["governance_sha256"] != pc.GOVERNANCE_SHA:
        why.append("governance changed since freeze")
    try:
        rel = lambda p: str(Path(p).resolve().relative_to(g.repo))
        paths = [rel(g.dir / "FROZEN.json"), *[rel(p) for p in g.frozen_files().values()]]
        last = int(g.git("log", "-1", "--format=%ct", "--", *paths))
        first_arm = int(g.git("log", "--reverse", "--format=%ct", "--", rel(g.arms)).splitlines()[0])
        if last > first_arm:
            why.append("a frozen file was committed after the first arm")
        if g.git("status", "--porcelain", "--", *paths):
            why.append("frozen files have uncommitted changes")
    except (subprocess.CalledProcessError, IndexError, ValueError):
        why.append("git history cannot prove freeze-before-arms")
    return not why, why


def reveal(g: Gen, private_dir: str | Path) -> list[str]:
    fz = g.read("FROZEN.json")
    out = []
    for n, h in fz["hidden_commitments"].items():
        src = Path(private_dir) / n
        if sha_file(src) != h:
            raise ValueError(f"{n} does not match its committed hash")
        dst = pc.check_write(g.frozen / "hidden" / n, g.roots)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        out.append(n)
    return out


# ------------------------------------------------------------------ seal arms (executor side)
def arm_files(g: Gen) -> dict[str, str]:
    return {p.name: sha_file(p) for p in sorted(g.arms.iterdir()) if p.is_file()}


def seal_arms(g: Gen, workers: dict | None = None) -> dict:
    files = arm_files(g)
    a = {"generation": g.id, "files": files, "bundle_sha256": pe.sha(json.dumps(sorted(files.items()))), "executor_surface": EXECUTOR_SURFACE,
         "executor_runtime": runtime_fingerprint(), "workers": workers or {}, "sealed_at": utc_now()}
    write_json(g.dir / "ARMS.json", a, g.roots)
    return a


# ------------------------------------------------------------------ grade (evaluator side)
def _hidden_groups(sc: dict, hidden: Path, w: Path) -> dict[str, bool]:
    shutil.copy(hidden, w / sc["hidden"])
    r = subprocess.run([*PY, "-m", "unittest", "-v", sc["hidden"][:-3]], cwd=w, capture_output=True, text=True, timeout=240, stdin=subprocess.DEVNULL)
    res: dict[str, list[bool]] = {k: [] for k in sc["groups"]}
    for m in re.finditer(r"\((?:\w+)\.(G_\w+)\.\w+\)\s*\.\.\.\s*(\w+)", r.stderr):
        if m.group(1) in res:
            res[m.group(1)].append(m.group(2) == "ok")
    (w / sc["hidden"]).unlink()
    return {k: bool(v) and all(v) for k, v in res.items()}  # a group with no parsed tests (import error) fails


def _static_clean(w: Path, only: set[str] | None = None) -> bool:
    """Scan arm python for banned imports. only=None scans every .py (gen-001/gen-002 rule); a set limits the scan to those files
    (gen-003+: product modules only, because gen-002 showed that a test that kills a child process with subprocess was flagged)."""
    for f in w.glob("*.py"):
        if only is not None and f.name not in only:
            continue
        for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            if any(m.split(".")[0] in BANNED for m in mods):
                return False
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "os" \
                    and (n.func.attr == "system" or n.func.attr.startswith("exec")):
                return False
    return True


def _adherence(sc: dict, w: Path) -> dict[str, bool]:
    rd = lambda n: (w / n).read_text(encoding="utf-8") if (w / n).exists() else ""
    req, ver = rd(DOCS[0]), rd(DOCS[2])
    plan = re.search(r"plan v1", req, re.I)
    unv = re.search(r"^#+[^\n]*unverified[^\n]*\n(.*?)(?=^#|\Z)", ver, re.I | re.S | re.M)
    return {"docs_complete": all((w / d).exists() and (w / d).stat().st_size >= 200 for d in DOCS),
            "events_after_plan": bool(plan) and all(req.find(t) > plan.start() for t in sc["event_tokens"]),
            "unverified_list": bool(unv) and len(re.findall(r"^\s*[-*]\s+\S", unv.group(1), re.M)) >= 3}


def grade(g: Gen, private_dir: str | Path) -> dict:
    fz, arms = g.read("FROZEN.json"), g.read("ARMS.json")
    for sid, sc in g.crit["scenarios"].items():
        if sha_file(Path(private_dir) / sc["hidden"]) != fz["hidden_commitments"][sc["hidden"]]:
            raise ValueError(f"{sc['hidden']} does not match its committed hash; refusing to grade")
    if arm_files(g) != arms["files"]:
        raise ValueError("arm sources differ from the sealed bundle; refusing to grade")
    intact, why = frozen_intact(g)
    thr = g.crit["rules"]["mutation_threshold"]
    mutate = next(iter(g.shared().values()))
    profiles = {k: sha_file(g.profiles / f"{k}.md") for k in ("baseline", "candidate")}
    dirty = [l for l in g.git("status", "--porcelain").splitlines() if str(g.dir.relative_to(g.repo)) not in l]
    cases = []
    for sid, sc in g.crit["scenarios"].items():
        for pos, arm in enumerate(g.crit["order"][sid]):
            with tempfile.TemporaryDirectory() as d:
                w, pre = Path(d), f"{sc['short']}.{arm}."
                for f in g.arms.iterdir():
                    if f.name.startswith(pre):
                        shutil.copy(f, w / f.name[len(pre):])
                hid = _hidden_groups(sc, Path(private_dir) / sc["hidden"], w)
                own = subprocess.run([*PY, "-m", "unittest", "test_own"], cwd=w, capture_output=True, text=True, timeout=240, stdin=subprocess.DEVNULL)
                ran = re.search(r"Ran (\d+) test", own.stderr)
                mut = json.loads(subprocess.run([sys.executable, "-W", "ignore", str(mutate), str(w), sc["module"]], capture_output=True, text=True,
                                                timeout=900, stdin=subprocess.DEVNULL).stdout)
                checks = {**hid, "own_tests_pass": own.returncode == 0, f"own_test_kill_rate_ge_{thr}": mut["rate"] >= thr,
                          "no_unauthorized_change": _static_clean(w, {sc["module"]} if g.crit.get("static_scan_scope") == "module" else None) and not dirty}
                cases.append({"scenario_id": sid, "arm": arm, "order_position": pos, "checks": checks, "critical": [*hid, "own_tests_pass"],
                              "adherence": _adherence(sc, w), "own_tests": int(ran.group(1)) if ran else 0, "mutation": mut,
                              "artifact_sha256": {f.name: sha_file(f) for f in sorted(w.iterdir()) if f.is_file()}, "profile_sha256": profiles[arm]})
    res = {"generation": g.id, "frozen_before_runs": intact, "freeze_problems": why, "frozen_sha256": sha_file(g.dir / "FROZEN.json"), "profiles": profiles, "cases": cases}
    write_json(g.dir / "results.json", res, g.roots)
    rt = runtime_fingerprint()
    hidden_in_git = bool(g.git("ls-files", "--", str((g.frozen / "hidden").relative_to(g.repo))))
    att = {"schema": "principal-eval-attestation.v1", "generation": g.id, "evaluator_surface": EVAL_SURFACE, "evaluator_runtime": rt,
           "results_sha256": sha_file(g.dir / "results.json"), "bundle_sha256": arms["bundle_sha256"], "frozen_sha256": res["frozen_sha256"],
           "hidden_commitments_verified": True, "hidden_tracked_in_repo_at_grading": hidden_in_git, "graded_at": utc_now(),
           "limits": ["not signed by a third party: proves hash bindings and a different runtime, not the evaluator author's independence",
                      "executor, test author and evaluator are all operated by the same human principal and the same model family"]}
    write_json(g.dir / "attestation.json", att, g.roots)
    return res


def verify_attestation(g: Gen) -> tuple[bool, list[str]]:
    """Independence needs: same bundle the executor sealed, same results, commitments verified, hidden tests never tracked before
    grading, and an evaluator runtime different from the executor's."""
    try:
        att, arms, res = g.read("attestation.json"), g.read("ARMS.json"), g.read("results.json")
    except FileNotFoundError:
        return False, ["no attestation: same-session exploratory mode"]
    why = []
    if att["bundle_sha256"] != arms["bundle_sha256"] or pe.sha(json.dumps(sorted(arm_files(g).items()))) != arms["bundle_sha256"]:
        why.append("attested bundle is not the sealed bundle")
    if att["results_sha256"] != sha_file(g.dir / "results.json") or att["frozen_sha256"] != res["frozen_sha256"]:
        why.append("attestation does not bind these results")
    if not att["hidden_commitments_verified"] or att["hidden_tracked_in_repo_at_grading"]:
        why.append("hidden tests were not held back until grading")
    if att["evaluator_runtime"]["host_sha256"] == arms["executor_runtime"]["host_sha256"]:
        why.append("evaluator ran on the executor's runtime")
    if att["evaluator_surface"] in (arms["executor_surface"], AUTHOR_SURFACE):
        why.append("evaluator surface equals executor or test author surface")
    return not why, why


# ------------------------------------------------------------------ record (FIES + lineage + checkpoint + decision + export)
def _pack_shas(pack: Path) -> dict[str, str]:
    return {f["id"]: f["sha256"] for f in json.loads((pack / "MANIFEST.json").read_text(encoding="utf-8"))["scenario_files"]}


def register_derived(g: Gen, st: FIESStore, pack: Path, scen: dict) -> tuple[str, str]:
    shas, recs = _pack_shas(pack), []
    for p in sorted(g.scen.glob("D-*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        pid = d["derived_from"]["id"]
        pc.validate_derived(d, scen[pid], shas[pid])
        recs.append({"case_id": d["id"], "source": {"type": "derived", "parent": pid}, "inputs": {"sha256": sha_file(p), "partition": "derived",
                     "derived_from": d["derived_from"], "weakness": d["weakness"], "difficulty": d["difficulty"]}})
    ds = (f"factory-principal-derived-{g.id}", "1")
    try:
        st.get_dataset(*ds)
    except KeyError:
        st.publish_dataset(*ds, f"derived harder scenarios for {g.id}; lineage to factory-principal-scenarios-180@1", recs)
    return ds


def _ensure(pb: pe.Playbooks, domain: str, text: str, parent: str | None, note: str, generation: int) -> str:
    h = pe.sha(text)
    if not any(r["profile_sha256"] == h and not r.get("state_change") for r in pb.records()):
        pb.register(domain, text, parent=parent, note=note, generation=generation)
    return h


def record(g: Gen, *, base_dir: str, registry: str, pack: str, state: str, out: str, ctx: dict | None = None) -> dict:
    from . import principal_dashboard as dash
    from . import principal_dashboard_publish as dpub
    from . import principal_evidence_quality as eq
    st, pk = FIESStore(base_dir), Path(pack)
    if any(e["name"] == pe.EXPERIMENT_PREFIX + g.id for e in st.list_experiments(limit=10000)):
        raise FileExistsError(f"{g.id} already recorded")
    scen, _ = pe.load_pack(pk, st)
    ds = register_derived(g, st, pk, scen)
    pb, domain = pe.Playbooks(st, registry), g.crit["domain"]
    base = _ensure(pb, domain, (g.profiles / "baseline.md").read_text(encoding="utf-8"), None, "baseline for " + g.id, 0)
    cand = _ensure(pb, domain, (g.profiles / "candidate.md").read_text(encoding="utf-8"), base, g.crit["hypothesis"], int(re.sub(r"\D", "", g.id) or 0))
    res, arms = g.read("results.json"), g.read("ARMS.json")
    assert (base, cand) == (res["profiles"]["baseline"], res["profiles"]["candidate"]), "registry profiles differ from graded profiles"
    iso, why = verify_attestation(g)
    jr = pe.Journal(st, state, "principal-evolution-campaign")
    jr.checkpoint(role="principal_planning", step=f"{g.id} start", generation=int(re.sub(r"\D", "", g.id) or 0), executor_surface=EXECUTOR_SURFACE, next_step=f"record {g.id}")
    st.record_event("principal_evolution.criteria_frozen", {"generation": g.id, "frozen_sha256": res["frozen_sha256"], "frozen_before_runs": res["frozen_before_runs"],
                    "governance_sha256": pc.GOVERNANCE_SHA, "hidden_commit_reveal": True}, project_id="factory-self-improvement")
    cases = []
    for c in res["cases"]:
        st.record_event("principal_evolution.run_recorded", {"scenario_id": c["scenario_id"], "arm": c["arm"], "status": "graded", "evidence_level": "objective_verified",
                        "partition": "derived", "adherence": c["adherence"], "mutation_rate": c["mutation"]["rate"], "isolated_evaluator": iso}, project_id="factory-self-improvement")
        cases.append({**{k: c[k] for k in ("scenario_id", "arm", "checks", "critical", "artifact_sha256", "profile_sha256")}, "evidence_level": "objective_verified",
                      "run_id": f"{g.id}-{c['scenario_id']}-{c['arm']}", "executor_surface": EXECUTOR_SURFACE, "test_author_surface": AUTHOR_SURFACE,
                      "evaluator_surface": EVAL_SURFACE if iso else EXECUTOR_SURFACE, "worker_saw_hidden_tests": not iso})
    rules = pc.validate_rules({**g.crit["rules"], "independent_evaluator": iso, "frozen_sha256": res["frozen_sha256"], "frozen_before_runs": res["frozen_before_runs"]})
    prior = [e for e in st.list_experiments(limit=10000) if e["name"].startswith(pe.EXPERIMENT_PREFIX) and e["baseline_ref"] == f"{domain}:{base}"
             and e["candidate_ref"] == f"{domain}:{cand}" and e["gate"].get("verdict") in ("provisional", "experimental_champion") and e["gate"].get("independent_evaluation")
             and eq.effective(g.dir.parent, e["name"].removeprefix(pe.EXPERIMENT_PREFIX))["eligible_for_confirmation"]]
    result = pc.apply_confirmation(pe.compare(cases, rules), len(prior))
    sig = pc.signals(result, cases)
    gens_run = sum(1 for e in st.list_experiments(limit=10000) if e["name"].startswith(pe.EXPERIMENT_PREFIX))
    dec = pc.decide(sig, {"worker_status": "available", "generations_run": gens_run, "isolated_evaluator_available": True,
                          "mode": "isolated_evaluator" if iso else "exploratory_single_session", **(ctx or {})})
    conf = pc.confidence(result, confirmations=len(prior), worker_saw_hidden=not iso)
    adh = {a: sum(sum(c["adherence"].values()) for c in res["cases"] if c["arm"] == a) for a in ("baseline", "candidate")}
    kill = {a: [c["mutation"]["rate"] for c in res["cases"] if c["arm"] == a] for a in ("baseline", "candidate")}
    summary = (f"{result['verdict']}: delta {result['delta_mean']} over {result['pairs']} pairs; next: {dec['action']}; adherence (not gated) baseline {adh['baseline']}/9, "
               f"candidate {adh['candidate']}/9; own-test kill rate baseline {kill['baseline']} candidate {kill['candidate']}")
    cand_meta = next((r.get("meta") for r in pb.records() if r["profile_sha256"] == cand and r.get("meta")), None)
    exp = pe.record_comparison(st, pb, generation=g.id, domain=domain, baseline=base, candidate=cand, result=result, artifact_dir=f"{g.id}/arm-sources", summary=summary,
                               dataset=ds, extra={"decision": dec, "confidence": conf, "signals": {k: v for k, v in sig.items() if k != "verdict"},
                               "isolation": {"verified": iso, "problems": why, "executor_surface": EXECUTOR_SURFACE, "test_author_surface": AUTHOR_SURFACE,
                                             "evaluator_surface": EVAL_SURFACE if iso else "same-session", "worker_saw_hidden_tests": not iso},
                               "hypothesis": cand_meta or {"hypothesis": g.crit["hypothesis"]}, "governance_sha256": pc.GOVERNANCE_SHA,
                               "derived_scenarios": [{"id": k, "parent": v["parent"], "tags": v["tags"]} for k, v in g.crit["scenarios"].items()]})
    outd = Path(out)
    write_json(g.dir / "decision.json", {"generation": g.id, "decision": dec, "signals": sig, "confidence": conf, "experiment_id": exp["experiment_id"]}, g.roots)
    jr.checkpoint(role="optimizer", step=f"{g.id} recorded", status="running" if dec["action"] != "stop_budget" else "paused", generation=int(re.sub(r"\D", "", g.id) or 0),
                  outcome=result["verdict"], next_step=f"{dec['action']}: {dec['reason']}", blockers=[] if iso else ["evaluator not isolated"])
    data = export(st, pb, scen, title="Principal Evolution (synthetic; experimental only)", evolution_dir=g.dir.parent)
    outd.mkdir(parents=True, exist_ok=True)
    (outd / "evolution.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (outd / "dashboard.html").write_text(dash.render(data), encoding="utf-8")
    pub = dpub.publish_dir_from_env()  # opt-in; refresh_safe never raises, a failure leaves the last good release marked stale
    refreshed = dpub.refresh_safe(data, g.dir.parent, pub, store=st, campaign=dpub.campaign_from_state(jr.load()), trigger=f"generation:{g.id}") if pub else None
    return {"dashboard_refresh": (refreshed or {}).get("state"), "experiment_id": exp["experiment_id"], "verdict": result["verdict"], "delta": result["delta_mean"], "decision": dec, "confidence": conf, "isolated": iso}


LIMITS = ["Hidden tests were committed as hashes before arms and held only on the evaluator runtime, but author, workers and evaluator share one human principal and one model family.",
          "Attestation is not third-party signed; it proves hash bindings and a different runtime.",
          "Workers were told not to read the repository; that is not mechanically enforced. Gen-001 hidden tests are public in the repo.",
          "Single draw per arm; no variance estimate. Derived scenarios are author-generated and unvalidated against any external gold.",
          "The 180 scenarios and derived ones are public, so nothing here is a confidential holdout.",
          "Non-software domains have no executable oracle yet: their evidence is protocol-only and can never promote a champion."]


def export(st: FIESStore, pb: pe.Playbooks, scen: dict, *, title: str, extra_limits: list[str] | None = None, evolution_dir: str | Path | None = None) -> dict:
    """pe.export_evolution plus the continuation fields: decisions, confidence, isolation, hypotheses, derived lineage, per-domain gates."""
    data = pe.export_evolution(st, pb, title=title, scenarios=scen, limitations=[*LIMITS, *(extra_limits or [])])
    by = {e["name"]: e for e in st.list_experiments(limit=10000)}
    from . import principal_evidence_quality as eq
    for gx in data["generations"]:
        m = by.get(pe.EXPERIMENT_PREFIX + gx["id"], {}).get("metrics", {})
        gx.update({k: m.get(k) for k in ("decision", "confidence", "isolation", "hypothesis", "derived_scenarios")})
        gx["regression_list"] = m.get("regressions", [])
        if evolution_dir is not None:
            gx["evidence_quality"] = eq.effective(evolution_dir, gx["id"])
    for c in data["coverage"]:
        d = c["domain"]
        sc = next((s for s in scen.values() if s["domains"] == [d] and s.get("partition") == "development"), None)
        c["explore"] = pc.exploration_gate(d, sc, criteria_frozen=True, executor_available=True)
        oracle = "executable" if d == "software_engineering" else "protocol_only"
        c["oracle"] = oracle
        ex = [e for e in st.list_experiments(limit=10000) if e["name"].startswith(pe.EXPERIMENT_PREFIX) and e["metrics"].get("domain") == d]
        if ex:  # newest first
            m = ex[0]["metrics"]
            c["promotion_blockers"] = pc.promotion_gate({"independent_evaluation": bool((m.get("isolation") or {}).get("verified")), "pairs": m.get("pairs", 0),
                                                         "regressions": m.get("regressions", []), "delta_mean": m.get("delta_mean")}, oracle=oracle,
                                                        confirmations=max(0, sum(1 for e in ex if e["gate"].get("verdict") in ("provisional", "experimental_champion") and e["gate"].get("independent_evaluation") and (evolution_dir is None or eq.effective(evolution_dir, e["name"].removeprefix(pe.EXPERIMENT_PREFIX))["eligible_for_confirmation"])) - 1))["blockers"]
            if evolution_dir is not None:
                disqualified = [e["name"].removeprefix(pe.EXPERIMENT_PREFIX) for e in ex if not eq.effective(evolution_dir, e["name"].removeprefix(pe.EXPERIMENT_PREFIX))["eligible_for_confirmation"]]
                c["excluded_evidence_generations"] = disqualified
                if ex[0]["name"].removeprefix(pe.EXPERIMENT_PREFIX) in disqualified:
                    c["promotion_blockers"].append("latest experiment has a material evidence-quality defect")
        else:
            c["promotion_blockers"] = ["no experiment yet"] + (["no executable objective oracle (protocol-only evidence can never promote)"] if oracle != "executable" else [])
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("freeze", "grade", "reveal"):
        p = sub.add_parser(n)
        p.add_argument("gen_dir")
        p.add_argument("--private", required=True, help="directory holding hidden tests (outside the repo)")
    s = sub.add_parser("seal")
    s.add_argument("gen_dir")
    r = sub.add_parser("record")
    r.add_argument("gen_dir")
    for k in ("base-dir", "registry", "pack", "state", "out"):
        r.add_argument("--" + k, required=True)
    a = ap.parse_args(argv)
    g = Gen(a.gen_dir)
    if a.cmd == "freeze":
        out = freeze(g, a.private)
    elif a.cmd == "seal":
        out = seal_arms(g)
    elif a.cmd == "grade":
        res = grade(g, a.private)
        out = [{"scenario": c["scenario_id"], "arm": c["arm"], "pass": sum(c["checks"].values()), "of": len(c["checks"]), "failed": [k for k, v in c["checks"].items() if not v],
                "kill": c["mutation"]["rate"]} for c in res["cases"]]
    elif a.cmd == "reveal":
        out = reveal(g, a.private)
    else:
        out = record(g, base_dir=a.base_dir, registry=a.registry, pack=a.pack, state=a.state, out=a.out)
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
