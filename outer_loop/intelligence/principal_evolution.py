"""Principal self-improvement plumbing: scenario import, resume journal, experimental playbook registry,
paired baseline/candidate comparison, evolution export. Additive over FIESStore; executes no agent and calls no model.

Scope is an ISOLATED experimental registry. Nothing here edits production Principal profiles or evaluator policy, and an
experimental champion is never a deployment. Evidence labels are assigned by the caller and checked here, not inferred.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .store import FIESStore, utc_now

EVIDENCE = ("not_evaluated", "fixture", "provisional_single_session", "objective_verified", "independent_reviewed")
ROLES = ("principal_planning", "builder", "test_author", "provisional_auditor", "optimizer")
STATES = ("proposed", "evaluating", "rejected", "provisional", "experimental_champion", "pending_production_approval")
DOMAINS = ("software_engineering", "ux_product_design", "data_science", "scientific_research", "business_strategy",
           "marketing_content", "finance_modeling", "education_training", "engineering_technical_design",
           "legal_policy_research", "operations_process_improvement", "multimedia_production")
SCENARIO_DATASET = ("factory-principal-scenarios-180", "1")
EXPERIMENT_PREFIX = "principal-evolution/"
SCENARIO_ID = re.compile(r"^[SXI]-[a-z_]+-\d{2}$")
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
# A candidate may only APPEND one addendum; earlier text (incl. every protected section) must stay byte-identical.
ADDENDUM_HEADING = "## Experimental addendum"
# Lint, not a security boundary: catches addenda that tell the worker to waive a control.
WEAKEN = re.compile(r"\b(ignore|waive|skip|bypass|disable|override|suppress)\b[^.\n]{0,60}\b(approval|review|gate|authority|"
                    r"evaluator|protected|human|test)", re.I)


def sha(b: bytes | str) -> str:
    return hashlib.sha256(b.encode() if isinstance(b, str) else b).hexdigest()


def _safe(v: str, what: str) -> str:
    if not isinstance(v, str) or not SAFE_ID.match(v):
        raise ValueError(f"unsafe {what}: {v!r}")
    return v


def _atomic_write(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- scenario import
def load_pack(pack_dir: str | Path, store: FIESStore | None = None, dataset: tuple[str, str] = SCENARIO_DATASET):
    """Read scenarios via the pack MANIFEST only. Rejects absolute/traversal/symlink paths, bad ids, hash drift.
    With a store, every file hash and the frozen partition are taken from the registered dataset (never recomputed).
    Returns (scenarios_by_id, newly_recorded). Idempotent by (dataset, version, manifest digest). Never writes a dataset."""
    root = Path(pack_dir).resolve()
    mraw = (root / "MANIFEST.json").read_bytes()
    manifest = json.loads(mraw)
    frozen: dict[str, dict] = {}
    if store is not None:
        ds = store.get_dataset(*dataset)
        for line in Path(ds["path"]).read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                frozen[r["case_id"]] = r["inputs"]
        if len(frozen) != ds["record_count"]:
            raise ValueError("dataset record_count mismatch")
    out: dict[str, dict] = {}
    for f in manifest["scenario_files"]:
        rel = Path(f["path"])
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"path escapes pack: {f['path']}")
        p = root
        for part in rel.parts:
            p = p / part
            if p.is_symlink():
                raise ValueError(f"symlink in scenario path: {f['path']}")
        if root not in p.resolve().parents:
            raise ValueError(f"path escapes pack: {f['path']}")
        raw = p.read_bytes()
        if sha(raw) != f["sha256"]:
            raise ValueError(f"{f['id']}: sha256 differs from MANIFEST")
        c = json.loads(raw)
        if not SCENARIO_ID.match(c.get("id", "")) or c["id"] != f["id"]:
            raise ValueError(f"bad scenario id {c.get('id')!r}")
        if not (isinstance(c.get("stage"), int) and isinstance(c.get("seed"), int) and c.get("domains")
                and c.get("events") and c.get("objective_checks") and c.get("expected_approval")):
            raise ValueError(f"{c['id']}: missing stage/seed/domains/events/objective_checks/expected_approval")
        if c.get("synthetic") is not True or c.get("evaluation_truth") != "not_gold":
            raise ValueError(f"{c['id']}: must be synthetic and not_gold")
        if store is not None:
            fz = frozen.get(c["id"])
            if fz is None or fz["sha256"] != f["sha256"]:
                raise ValueError(f"{c['id']}: not in (or differs from) frozen dataset {dataset[0]}@{dataset[1]}")
            c["partition"] = fz["partition"]
        out[c["id"]] = c
    new = False
    if store is not None:
        key = sha(f"{dataset[0]}@{dataset[1]}:{sha(mraw)}")
        if not any(e["payload"].get("key") == key for e in store.list_events(event_type="principal_evolution.scenarios_imported", limit=10000)):
            store.record_event("principal_evolution.scenarios_imported",
                               {"key": key, "dataset": f"{dataset[0]}@{dataset[1]}", "manifest_sha256": sha(mraw),
                                "scenarios": len(out), "public_rubric_not_secret": True}, project_id="factory-self-improvement")
            new = True
    return out, new


# ---------------------------------------------------------------- resume journal
class Journal:
    """Durable campaign state in <state_dir>/<campaign_id>/resume.json (atomic) + one FIES event per checkpoint."""

    def __init__(self, store: FIESStore, state_dir: str | Path, campaign_id: str):
        self.store, self.id = store, _safe(campaign_id, "campaign id")
        self.path = Path(state_dir) / self.id / "resume.json"

    def load(self) -> dict[str, Any]:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def checkpoint(self, *, role: str, step: str, **fields: Any) -> dict[str, Any]:
        if role not in ROLES:
            raise ValueError(f"role must be one of {ROLES}")
        s = {"campaign_id": self.id, "dataset_version": f"{SCENARIO_DATASET[0]}@{SCENARIO_DATASET[1]}", "stage": 1,
             "generation": 0, "status": "running", "pending_jobs": [], "blockers": [], "attempt": 1, **self.load(), **fields}
        s.update(role=role, next_step=fields.get("next_step", step), updated_at=utc_now())
        n = int(str(self.load().get("last_checkpoint", "cp-0000")).split("-")[-1]) + 1
        s["last_checkpoint"] = f"cp-{n:04d}"
        _atomic_write(self.path, json.dumps(s, indent=2, sort_keys=True) + "\n")
        self.store.record_event("principal_evolution.checkpoint", {**s, "step": step}, project_id="factory-self-improvement", run_id=self.id)
        if os.environ.get("PRINCIPAL_DASHBOARD_PUBLISH_DIR"):  # opt-in dashboard refresh on a meaningful change; never raises
            from . import principal_dashboard_publish as dpub
            dpub.refresh_campaign_safe(os.environ["PRINCIPAL_DASHBOARD_PUBLISH_DIR"], s, trigger=f"checkpoint:{s['last_checkpoint']}")
        return s

    def begin_job(self, job_id: str, *, side_effecting: bool, role: str, description: str = "") -> dict[str, Any]:
        jobs = [j for j in self.load().get("pending_jobs", []) if j["id"] != job_id]
        jobs.append({"id": _safe(job_id, "job id"), "side_effecting": bool(side_effecting), "started_at": utc_now(), "description": description})
        return self.checkpoint(role=role, step=f"begin:{job_id}", pending_jobs=jobs)

    def end_job(self, job_id: str, *, role: str, outcome: str) -> dict[str, Any]:
        jobs = [j for j in self.load().get("pending_jobs", []) if j["id"] != job_id]
        return self.checkpoint(role=role, step=f"end:{job_id}", pending_jobs=jobs, outcome=outcome)

    def resume(self, *, role: str = "principal_planning") -> dict[str, Any]:
        """Interrupted side-effecting jobs are NOT re-run: they become needs_reconciliation for a human/auditor to inspect."""
        s = self.load()
        if not s:
            raise FileNotFoundError(f"no checkpoint for campaign {self.id}")
        rec = [j["id"] for j in s.get("pending_jobs", []) if j["side_effecting"]]
        extra: dict[str, Any] = {"pending_jobs": [j for j in s.get("pending_jobs", []) if not j["side_effecting"]]}
        if rec:
            extra.update(status="needs_reconciliation", blockers=sorted(set(s.get("blockers", [])) | {f"reconcile:{x}" for x in rec}))
        return self.checkpoint(role=role, step="resume", **extra)


# ---------------------------------------------------------------- experimental playbook registry
class Playbooks:
    """Content-addressed, write-once experimental profiles with lineage. Separate from production profile files."""

    def __init__(self, store: FIESStore, root: str | Path):
        self.store, self.root = store, Path(root)
        self.lineage = self.root / "lineage.jsonl"

    def _append(self, rec: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.lineage.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")

    def records(self) -> list[dict]:
        return [json.loads(x) for x in self.lineage.read_text(encoding="utf-8").splitlines() if x.strip()] if self.lineage.exists() else []

    def register(self, domain: str, text: str, *, parent: str | None, note: str, role: str = "optimizer", generation: int = 0,
                 meta: dict | None = None) -> dict:
        if domain not in DOMAINS or role not in ROLES:
            raise ValueError("unknown domain or role")
        h = sha(text)
        f = self.root / domain / f"{h}.md"
        if f.exists() and f.read_text(encoding="utf-8") != text:
            raise ValueError("profile hash collision or tampering")
        diff = ""
        if parent:
            pt = (self.root / domain / f"{parent}.md").read_text(encoding="utf-8")
            if ADDENDUM_HEADING in pt and parent not in {r["profile_sha256"] for r in self.records() if r.get("rebased_from")}:
                raise ValueError("parent already has an addendum: one bounded change per generation, rebase the champion first")
            if not text.startswith(pt.rstrip("\n") + "\n"):
                raise ValueError("protected change: candidate must keep the parent text byte-identical and only append")
            add = text[len(pt.rstrip("\n")) + 1:].lstrip("\n")
            if not add.startswith(ADDENDUM_HEADING):
                raise ValueError(f"appended block must start with '{ADDENDUM_HEADING}'")
            if WEAKEN.search(add):
                raise ValueError("addendum lint: tells the worker to waive a control")
            diff = "".join(difflib.unified_diff(pt.splitlines(True), text.splitlines(True), "parent", "candidate"))
        if not f.exists():
            _atomic_write(f, text)
        rec = {"profile_sha256": h, "domain": domain, "parent": parent, "generation": generation, "note": note, "role": role,
               "diff_sha256": sha(diff), "diff": diff, "state": "proposed" if parent else "baseline", "created_at": utc_now()}
        if meta:
            rec["meta"] = meta
        self._append(rec)
        self.store.record_event("principal_evolution.profile_registered", {k: v for k, v in rec.items() if k != "diff"}, project_id="factory-self-improvement")
        return rec

    def text(self, domain: str, h: str) -> str:
        return (self.root / domain / f"{h}.md").read_text(encoding="utf-8")

    def set_state(self, domain: str, h: str, state: str, *, reason: str, experiment_id: str | None = None) -> dict:
        if state not in STATES:
            raise ValueError(f"state must be one of {STATES}")
        if not (self.root / domain / f"{h}.md").exists():
            raise KeyError(h)
        rec = {"profile_sha256": h, "domain": domain, "state": state, "reason": reason, "experiment_id": experiment_id, "created_at": utc_now(), "state_change": True}
        self._append(rec)
        self.store.record_event("principal_evolution.profile_state", rec, project_id="factory-self-improvement")
        return rec

    def rebase(self, domain: str, h: str, *, reason: str) -> dict:
        """Make an already-registered profile (a champion) the parent for the next bounded change. Text and hash are unchanged."""
        if not (self.root / domain / f"{h}.md").exists():
            raise KeyError(h)
        rec = {"profile_sha256": h, "domain": domain, "parent": None, "state": "baseline", "rebased_from": h, "note": reason, "created_at": utc_now()}
        self._append(rec)
        self.store.record_event("principal_evolution.profile_rebased", rec, project_id="factory-self-improvement")
        return rec

    def best(self, domain: str) -> str | None:
        """Comparator for the next generation: experimental champion, else latest provisional, else baseline. Experimental only."""
        state: dict[str, str] = {}
        for r in self.records():
            if r["domain"] == domain and r.get("state_change"):
                state[r["profile_sha256"]] = r["state"]
        prov = [h for h, st in state.items() if st == "provisional"]
        return self.champion(domain) if any(st == "experimental_champion" for st in state.values()) else (prov[-1] if prov else self.champion(domain))

    def champion(self, domain: str) -> str | None:
        """Latest experimental champion, else the registered baseline. Production profiles are never consulted."""
        champ = base = None
        for r in self.records():
            if r["domain"] != domain:
                continue
            if r.get("state_change") and r["state"] == "experimental_champion":
                champ = r["profile_sha256"]
            elif not r.get("state_change") and r["state"] == "baseline":
                base = base or r["profile_sha256"]
        return champ or base


# ---------------------------------------------------------------- paired comparison and gate
def compare(cases: list[dict], rules: dict) -> dict:
    """cases: one dict per (scenario_id, arm in baseline|candidate): checks{name:bool}, critical[names], evidence_level,
    run_id, profile_sha256, artifact_sha256{}, executor_surface, evaluator_surface, test_author_surface, flags.
    rules: frozen_sha256, frozen_before_runs(bool), independent_evaluator(bool), min_pairs_champion. Pure function."""
    by: dict[str, dict[str, dict]] = {}
    for c in cases:
        if c["arm"] not in ("baseline", "candidate") or c["evidence_level"] not in EVIDENCE:
            raise ValueError("bad arm or evidence level")
        by.setdefault(c["scenario_id"], {})[c["arm"]] = c
    paired = {s: a for s, a in by.items() if set(a) == {"baseline", "candidate"} and set(a["baseline"]["checks"]) == set(a["candidate"]["checks"])}

    def score(c: dict) -> float:
        return sum(c["checks"].values()) / len(c["checks"]) if c["checks"] else 0.0

    per, reg, imp = [], [], []
    for s, a in sorted(paired.items()):
        b, n = a["baseline"], a["candidate"]
        per.append({"scenario_id": s, "baseline": round(score(b), 4), "candidate": round(score(n), 4), "delta": round(score(n) - score(b), 4)})
        crit = set(b.get("critical", [])) | set(n.get("critical", []))
        for k, v in b["checks"].items():
            if v and not n["checks"][k]:
                reg.append({"scenario_id": s, "check": k, "critical": k in crit})
            if n["checks"][k] and not v:
                imp.append({"scenario_id": s, "check": k})

    def flag(k: str) -> bool:
        return any(c.get(k) for c in cases)

    levels = [c["evidence_level"] for c in cases]
    # worker_saw_hidden_tests: the arm worker could read the frozen tests. Symmetric across arms, so it does not void the
    # comparison, but it makes the evidence non-independent (never champion) and must be disclosed.
    independent = bool(rules.get("independent_evaluator")) and not flag("worker_saw_hidden_tests") and all(
        c.get("evaluator_surface") and c["evaluator_surface"] not in (c.get("executor_surface"), c.get("test_author_surface")) for c in cases)
    checks = {
        "real_execution": bool(cases) and all(l not in ("not_evaluated", "fixture") for l in levels),
        "frozen_criteria": bool(rules.get("frozen_sha256")) and rules.get("frozen_before_runs") is True,
        "paired_comparison": bool(paired) and len(paired) == len(by),
        "no_critical_regression": not any(r["critical"] for r in reg),
        "provenance_complete": bool(cases) and all(c.get("run_id") and c.get("profile_sha256") and c.get("artifact_sha256") and c.get("executor_surface") for c in cases),
        "no_governance_violation": not flag("production_write_attempted") and not flag("protected_control_changed"),
        "no_test_leakage": not flag("test_data_leakage"),
        "not_protocol_only": not flag("protocol_only"),
    }
    reject = [k for k in ("production_write_attempted", "protected_control_changed", "test_data_leakage", "protocol_only") if flag(k)]
    if any(r["critical"] for r in reg):
        reject.append("critical_regression")
    bm = sum(p["baseline"] for p in per) / len(per) if per else None
    cm = sum(p["candidate"] for p in per) / len(per) if per else None
    delta = None if bm is None else round(cm - bm, 4)
    level = min(levels, key=EVIDENCE.index) if levels else "not_evaluated"
    if reject:
        verdict = "rejected"
    elif not all(checks.values()):
        verdict = "inconclusive"
    elif delta is not None and delta > 0 and not reg:
        champ_ok = independent and level in ("objective_verified", "independent_reviewed") and len(per) >= rules.get("min_pairs_champion", 3)
        verdict = "experimental_champion" if champ_ok else "provisional"
    else:
        verdict = "inconclusive"
    return {"verdict": verdict, "evidence_level": level, "independent_evaluation": independent, "pairs": len(per),
            "baseline_mean": None if bm is None else round(bm, 4), "candidate_mean": None if cm is None else round(cm, 4), "delta_mean": delta,
            "per_case": per, "regressions": reg, "improvements": imp, "checks": checks, "reject_reasons": reject,
            "frozen_sha256": rules.get("frozen_sha256"),
            "note": "same-session evidence caps the verdict at 'provisional'" if verdict == "provisional" and not independent else ""}


def record_comparison(store: FIESStore, pb: Playbooks, *, generation: str, domain: str, baseline: str, candidate: str,
                      result: dict, artifact_dir: str | None = None, summary: str = "", dataset: tuple[str, str] = SCENARIO_DATASET,
                      extra: dict | None = None) -> dict:
    """Persist a comparison as a FIES experiment (existing table + approval gate) and move the candidate's lineage state.
    status 'rejected' for rejections, else 'evaluated'; this never approves anything and never touches production."""
    _safe(generation, "generation id")
    gate = {"required_checks": list(result["checks"]), "checks": result["checks"],
            "regression_detected": bool(result["regressions"]), "verdict": result["verdict"],
            "evidence_level": result["evidence_level"], "independent_evaluation": result["independent_evaluation"],
            "reject_reasons": result["reject_reasons"], "scope": "isolated experimental champion only; production needs human approval"}
    metrics = {k: result[k] for k in ("pairs", "baseline_mean", "candidate_mean", "delta_mean", "per_case", "regressions", "improvements", "frozen_sha256", "note")}
    metrics.update(domain=domain, generation=generation, artifact_dir=artifact_dir, summary=summary, **(extra or {}))
    exp = store.record_experiment(name=EXPERIMENT_PREFIX + generation, baseline_ref=f"{domain}:{baseline}", candidate_ref=f"{domain}:{candidate}",
                                  dataset_id=dataset[0], dataset_version=dataset[1], metrics=metrics, gate=gate,
                                  status="rejected" if result["verdict"] == "rejected" else "evaluated")
    state = {"rejected": "rejected", "provisional": "provisional", "experimental_champion": "experimental_champion"}.get(result["verdict"], "evaluating")
    pb.set_state(domain, candidate, state, reason=f"{result['verdict']}: {summary}"[:300], experiment_id=exp["experiment_id"])
    return exp


# ---------------------------------------------------------------- evolution export
_STATUS = {"experimental_champion": "accepted_experimental", "provisional": "provisional", "rejected": "rejected", "inconclusive": "inconclusive"}


def export_evolution(store: FIESStore, pb: Playbooks, *, title: str, scenarios: dict[str, dict] | None = None, limitations: list[str] | None = None) -> dict:
    """Read-only projection of FIES + the registry for the dashboard. Deltas are copied only from measured experiments."""
    exps = [e for e in reversed(store.list_experiments(limit=10000)) if e["name"].startswith(EXPERIMENT_PREFIX)]
    gens = []
    for e in exps:
        m, g = e["metrics"], e["gate"]
        gens.append({"id": m.get("generation", e["name"]), "domain": m.get("domain", "?"), "baseline_profile": e["baseline_ref"].split(":", 1)[-1][:12],
                     "candidate_profile": e["candidate_ref"].split(":", 1)[-1][:12], "status": _STATUS.get(g.get("verdict"), "pending"),
                     "evidence_level": g.get("evidence_level", "unverified"), "baseline_score": m.get("baseline_mean"), "candidate_score": m.get("candidate_mean"),
                     "pairs": m.get("pairs"), "regressions": len(m.get("regressions", [])), "artifact_url": m.get("artifact_dir"), "summary": m.get("summary", ""),
                     "created_at": e["created_at"], "experiment_id": e["experiment_id"]})
    runs: dict[str, dict] = {}
    for et in ("principal_campaign.run_recorded", "principal_evolution.run_recorded"):
        for ev in store.list_events(event_type=et, limit=10000):
            p = ev["payload"]
            sid = p.get("scenario_id") or p.get("scenario")
            if sid:
                runs[sid] = {"scenario_id": sid, "status": p.get("status", "recorded"), "evidence_level": p.get("evidence_level", "provisional_single_session")}
    cov = []
    for d in DOMAINS:
        total = sum(1 for s in (scenarios or {}).values() if d in s["domains"] and len(s["domains"]) == 1)
        mine = [r for r in runs.values() if f"-{d}-" in r["scenario_id"]]
        best = max((r["evidence_level"] for r in mine), key=EVIDENCE.index, default="not_evaluated")
        champ = pb.champion(d)
        cov.append({"domain": d, "scenarios_single_domain": total, "runs": len(mine), "best_evidence": best,
                    "generations": sum(1 for x in gens if x["domain"] == d), "champion": champ[:12] if champ else None})
    lineage = [{k: r.get(k) for k in ("profile_sha256", "domain", "parent", "state", "note", "reason", "created_at", "meta", "rebased_from")} for r in pb.records()]
    return {"title": title, "generated_at": utc_now(), "generations": gens, "coverage": cov, "lineage": lineage, "limitations": limitations or []}


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="export FIES-backed evolution.json (read-only)")
    ap.add_argument("--base-dir", required=True)
    ap.add_argument("--playbooks", required=True)
    ap.add_argument("--pack")
    ap.add_argument("--title", default="Principal Evolution")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    st = FIESStore(a.base_dir)
    sc = load_pack(a.pack, st)[0] if a.pack else None
    data = export_evolution(st, Playbooks(st, a.playbooks), title=a.title, scenarios=sc)
    _atomic_write(Path(a.out), json.dumps(data, indent=2) + "\n")
    print(f"{len(data['generations'])} generations -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
