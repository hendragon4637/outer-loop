"""UX generation protocol (principal-ux-protocol/2): verify the freeze, seal the arms, stage them for the frozen evaluator, record.

Thin on purpose. Scoring, signals, decision and the FIES experiment come from the existing principal_evolution / principal_continuation
functions unchanged. Nothing here runs generated code; the private evaluator (hashed in FROZEN.json) does that, on the AI device.
UX has no independent objective oracle, so every case is protocol_only and compare() can return at most 'inconclusive'.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import principal_continuation as pc
from . import principal_evolution as pe
from . import principal_experiment as px
from .principal_artifact_evolution import _safe_text
from .store import FIESStore

SCENARIO = re.compile(r"^S-ux_product_design-([0-9]{2})$")
FLAT = re.compile(r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")
EVIDENCE_LEVEL = "provisional_single_session"
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _write(p: Path, obj: dict) -> None:
    p.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def verify_freeze(gen_dir: str | Path, evaluator: str | Path) -> dict:
    """Raise unless the frozen contract, both profiles and the evaluator still match FROZEN.json and the freeze precedes sealing."""
    g = Path(gen_dir)
    fz, crit = _json(g / "FROZEN.json"), _json(g / "frozen" / "criteria.json")
    problems = []
    if sha((g / "frozen" / "criteria.json").read_bytes()) != fz["criteria_sha256"]:
        raise ValueError("criteria.json changed after the freeze")
    for arm in ("baseline", "candidate"):
        if sha((g / "profiles" / f"{arm}.md").read_bytes()) != fz["profile_sha256"][arm]:
            problems.append(f"{arm} profile changed after the freeze")
    if sha(Path(evaluator).read_bytes()) != fz["evaluator_sha256"] or fz["evaluator_sha256"] != crit["evaluator"]["sha256"]:
        problems.append("evaluator does not match the frozen hash")
    for sid, s in crit["scenarios"].items():
        if sha((g / "frozen" / "scenarios" / f"{sid}.md").read_bytes()) != s["spec_sha256"]:
            problems.append(f"{sid} spec changed after the freeze")
    if sha((g / "frozen" / "OUTPUT_CONTRACT.md").read_bytes()) != crit["output_contract_sha256"]:
        problems.append("output contract changed after the freeze")
    arms = g / "ARMS.json"
    if arms.exists() and not _ts(_json(arms)["sealed_at"]) > _ts(fz["frozen_at"]):
        problems.append("arms were sealed before the freeze")
    if problems:
        raise ValueError("; ".join(problems))
    return {"frozen_at": fz["frozen_at"], "criteria_sha256": fz["criteria_sha256"], "profiles": fz["profile_sha256"]}


def preflight(gen_dir: str | Path) -> dict:
    """Register both profiles in a throwaway registry so the playbook lint and append-only rule fail before the freeze, not at recording time."""
    import tempfile
    g = Path(gen_dir)
    with tempfile.TemporaryDirectory() as t:
        pb = pe.Playbooks(FIESStore(t), str(Path(t) / "registry"))
        domain = _json(g / "frozen" / "criteria.json")["domain"] if (g / "frozen" / "criteria.json").exists() else "ux_product_design"
        base = px._ensure(pb, domain, (g / "profiles" / "baseline.md").read_text(encoding="utf-8"), None, "preflight", 0)
        cand = px._ensure(pb, domain, (g / "profiles" / "candidate.md").read_text(encoding="utf-8"), base, "preflight", 1)
    return {"baseline": base, "candidate": cand}


def seal(gen_dir: str | Path, arms_root: str | Path, *, executor_surface: str, sealed_at: str | None = None) -> dict:
    """Copy <arms_root>/<scenario>/<arm>/** into gen_dir/arm-sources/<Snn>.<arm>.<flat-name> and hash every file. Refuses to overwrite a seal."""
    g, root = Path(gen_dir), Path(arms_root).resolve()
    out = g / "arm-sources"
    if (g / "ARMS.json").exists() or out.exists():
        raise FileExistsError("arms already sealed")
    crit, files = _json(g / "frozen" / "criteria.json"), {}
    staged: dict[str, bytes] = {}
    excluded: dict[str, str] = {}
    for sid in crit["scenarios"]:
        case = "S" + SCENARIO.fullmatch(sid).group(1)
        for arm in ("baseline", "candidate"):
            d = root / sid / arm
            if not (d / "index.html").is_file():
                raise ValueError(f"missing arm: {sid}/{arm}")
            for f in sorted(d.rglob("*")):
                if f.is_symlink():
                    raise ValueError(f"symlink in arm: {f.relative_to(root)}")
                if not f.is_file():
                    continue
                name = f"{case}.{arm}." + "__".join(f.relative_to(d).parts)
                if not FLAT.fullmatch(name):
                    raise ValueError(f"unsupported file name in arm: {name}")
                raw = f.read_bytes()
                if f.suffix.lower() in BINARY:  # author screenshots: hashed on record, never copied into the text-only viewer sources
                    excluded[name] = sha(raw)
                    continue
                _safe_text(raw, name)  # UTF-8, size limit and credential scan: the same gate the viewer applies
                staged[name] = raw
    out.mkdir()
    for name, raw in staged.items():
        (out / name).write_bytes(raw)
        files[name] = sha(raw)
    arms = {"generation": g.name, "files": files, "bundle_sha256": sha(json.dumps(files, sort_keys=True).encode()), "executor_surface": executor_surface, "excluded_binary_sha256": excluded,
            "profiles": _json(g / "FROZEN.json")["profile_sha256"], "sealed_at": sealed_at or datetime.now(timezone.utc).isoformat()}
    _write(g / "ARMS.json", arms)
    return arms


def stage_for_eval(gen_dir: str | Path, out_root: str | Path) -> Path:
    """Rebuild <out_root>/<scenario>/<arm>/index.html from the sealed bytes, verifying every hash, for the evaluator to run against."""
    g, out = Path(gen_dir), Path(out_root)
    for name, digest in _json(g / "ARMS.json")["files"].items():
        raw = (g / "arm-sources" / name).read_bytes()
        if sha(raw) != digest:
            raise ValueError(f"sealed file changed: {name}")
        m = re.fullmatch(r"S([0-9]{2})\.(baseline|candidate)\.index\.html", name)
        if m:
            d = out / f"S-ux_product_design-{m.group(1)}" / m.group(2)
            d.mkdir(parents=True, exist_ok=True)
            (d / "index.html").write_bytes(raw)
    return out


def cases(gen_dir: str | Path, results: dict, *, executor_surface: str, evaluator_surface: str, test_author_surface: str) -> list[dict]:
    g = Path(gen_dir)
    arms, fz = _json(g / "ARMS.json"), _json(g / "FROZEN.json")
    out = []
    for r in results["results"]:
        if r.get("missing"):
            continue
        case = "S" + SCENARIO.fullmatch(r["scenario"]).group(1)
        out.append({"scenario_id": r["scenario"], "arm": r["arm"], "checks": r["checks"], "critical": [], "evidence_level": EVIDENCE_LEVEL,
                    "run_id": f"{g.name}-{r['scenario']}-{r['arm']}", "profile_sha256": fz["profile_sha256"][r["arm"]],
                    "artifact_sha256": {n.split(".", 2)[2]: h for n, h in arms["files"].items() if n.startswith(f"{case}.{r['arm']}.")},
                    "executor_surface": executor_surface, "test_author_surface": test_author_surface, "evaluator_surface": evaluator_surface,
                    "worker_saw_hidden_tests": False, "protocol_only": True})
    return out


def record(gen_dir: str | Path, results_path: str | Path, *, evaluator: str | Path, base_dir: str, registry: str,
           generations_run: int, executor_surface: str, evaluator_surface: str, test_author_surface: str, domain: str = "ux_product_design",
           pack: str | None = None) -> dict:
    """Score with the unchanged compare(), derive signals and the next action, record the FIES experiment and write results/decision/fies json.
    generations_run is the campaign's own count from the controller ledger, so the frozen 4-generation budget is neither bypassed nor mis-spent."""
    g = Path(gen_dir)
    fz = verify_freeze(g, evaluator)
    st = FIESStore(base_dir)
    if any(e["name"] == pe.EXPERIMENT_PREFIX + g.name for e in st.list_experiments(limit=10000)):
        raise FileExistsError(f"{g.name} already recorded")
    results, crit = _json(Path(results_path)), _json(g / "frozen" / "criteria.json")
    cs = cases(g, results, executor_surface=executor_surface, evaluator_surface=evaluator_surface, test_author_surface=test_author_surface)
    rules = pc.validate_rules({**pc.GOVERNANCE["floor"], "independent_evaluator": False, "frozen_sha256": fz["criteria_sha256"], "frozen_before_runs": True})  # exactly the floor, read not changed
    raw = pe.compare(cs, rules)
    result = raw
    if raw["reject_reasons"] == ["protocol_only"]:
        # compare() labels protocol-only evidence 'rejected', which would set the candidate's lineage state to rejected and misstate its merit.
        # UX has no oracle, so the honest label is 'inconclusive'; promotion stays impossible either way and the raw verdict is kept in the record.
        result = {**raw, "verdict": "inconclusive", "reject_reasons": [], "note": "protocol-only evidence: promotion-ineligible; compare() raw verdict was 'rejected' (protocol_only)"}
    result = pc.apply_confirmation(result, 0)
    sig = pc.signals(result, cs)
    dec = pc.decide(sig, {"worker_status": "available", "generations_run": generations_run, "isolated_evaluator_available": False, "mode": "exploratory_single_session"})
    conf = pc.confidence(result, confirmations=0, worker_saw_hidden=False)
    pe.load_pack(pack or g.parent.parent / "campaigns" / "progressive-180-v1", st)  # fails early if the scenario dataset the experiment cites is not registered
    pb = pe.Playbooks(st, registry)
    base = px._ensure(pb, domain, (g / "profiles" / "baseline.md").read_text(encoding="utf-8"), None, "baseline for " + g.name, 0)
    cand = px._ensure(pb, domain, (g / "profiles" / "candidate.md").read_text(encoding="utf-8"), base, crit["hypothesis"], int(re.sub(r"\D", "", g.name) or 0))
    assert (base, cand) == (fz["profiles"]["baseline"], fz["profiles"]["candidate"]), "registry profiles differ from the frozen profiles"
    ev_sha = sha(Path(evaluator).read_bytes())
    st.record_event("principal_evolution.criteria_frozen", {"generation": g.name, "frozen_sha256": fz["criteria_sha256"], "frozen_before_runs": True,
                    "governance_sha256": pc.GOVERNANCE_SHA, "protocol": crit["schema"]}, project_id="factory-self-improvement")
    for c in cs:
        st.record_event("principal_evolution.run_recorded", {"scenario_id": c["scenario_id"], "arm": c["arm"], "status": "graded", "evidence_level": EVIDENCE_LEVEL,
                        "partition": "development", "protocol_only": True, "checks_passed": sum(c["checks"].values()), "checks_total": len(c["checks"])},
                        project_id="factory-self-improvement")
    exp = pe.record_comparison(st, pb, generation=g.name, domain=domain, baseline=base, candidate=cand, result=result, artifact_dir=f"{g.name}/arm-sources",
                               summary=f"{result['verdict']}: delta {result['delta_mean']} over {result['pairs']} pairs (protocol-only, same model family); next: {dec['action']}",
                               extra={"decision": dec, "confidence": conf, "signals": {k: v for k, v in sig.items() if k != "verdict"}, "governance_sha256": pc.GOVERNANCE_SHA,
                                      "isolation": {"verified": False, "problems": ["same model family authored arms, tests and evaluator"], "executor_surface": executor_surface,
                                                    "test_author_surface": test_author_surface, "evaluator_surface": evaluator_surface, "worker_saw_hidden_tests": False},
                                      "recovery_class_checks": {s: v["recovery_class_checks"] for s, v in crit["scenarios"].items()}, "evaluator_sha256": ev_sha,
                                      "raw_compare": {"verdict": raw["verdict"], "reject_reasons": raw["reject_reasons"], "checks": raw["checks"]}})
    _write(g / "results.json", {"generation": g.name, "frozen_sha256": fz["criteria_sha256"], "frozen_before_runs": True, "profiles": {"baseline": base, "candidate": cand},
                                "evaluator_sha256": ev_sha, "evaluator_run": {k: results.get(k) for k in ("schema", "playwright", "browser")},
                                "cases": [{k: c[k] for k in ("scenario_id", "arm", "checks", "critical", "artifact_sha256", "profile_sha256", "run_id")} for c in cs],
                                "details": {f"{r['scenario']}.{r['arm']}": r.get("details", {}) for r in results["results"]}, "result": result})
    _write(g / "decision.json", {"generation": g.name, "decision": dec, "signals": sig, "confidence": conf, "experiment_id": exp["experiment_id"]})
    _write(g / "fies.json", {"experiment_id": exp["experiment_id"], "fies_status": exp.get("status", "evaluated"), "name": pe.EXPERIMENT_PREFIX + g.name})
    return {"experiment_id": exp["experiment_id"], "verdict": result["verdict"], "delta": result["delta_mean"], "decision": dec, "pairs": result["pairs"],
            "regressions": result["regressions"], "improvements": len(result["improvements"])}
