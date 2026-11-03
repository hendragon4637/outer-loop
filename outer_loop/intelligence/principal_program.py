"""Autonomous research program controller (PR #34). Sits above the bounded generation loop (principal_continuation / principal_experiment).

It plans, gates and records campaigns. It runs no generation, calls no model and no network, and writes only under its own state
directory. Source of truth is an append-only, hash-chained ledger; controller state is always a replay of that ledger, so a crash,
a restart or a second reader cannot disagree about what happened. Existing generation records are read, never written.

Rules it enforces (tests pin each one):
  - stop_budget closes a campaign successfully. The budget is never extended. More work needs a NEW campaign with its own charter,
    its own budget (<= GOVERNANCE) and an authorization record that binds that charter's hash. The controller never authorizes itself.
  - A positive frozen verdict counts as improvement only on a `valid` evidence-quality assessment (principal_program_evidence).
  - Materially defective evidence puts evaluator repair ahead of any new improvement campaign in that domain.
  - One campaign per domain lane. A held or blocked lane never blocks another domain.
  - Human-only actions (production profile, evaluator policy, credentials, deploy, ...) are recorded as human gates, never performed.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import principal_continuation as pc
from . import principal_evolution as pe
from . import principal_program_evidence as ev
from .store import FIESStore, utc_now

SE = "software_engineering"
SCOPE = "experimental_registry_only"
OBJECTIVES = ("improve_playbook", "evaluator_repair", "baseline_exploration")
DEFAULT_BUDGET = {"improve_playbook": 2, "evaluator_repair": 1, "baseline_exploration": 2}  # all <= GOVERNANCE max_generations_per_run
LEDGER_STATUS = ("awaiting_authorization", "authorized", "running", "completed", "needs_reconciliation")
GENESIS = "0" * 64
LIMITS = ["One principal and one model family run planning, execution and evaluation unless an assessment names a reviewer of another family",
          "Authorization and attestation records are unsigned: they bind hashes, not the identity of whoever wrote them",
          "The controller records what happened; it does not make any playbook better"]


class LedgerCorrupt(RuntimeError):
    pass


class BudgetSpent(RuntimeError):
    pass


def _h(e: dict) -> str:
    return pe.sha(json.dumps({k: v for k, v in e.items() if k != "sha256"}, sort_keys=True, separators=(",", ":")))


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


# ------------------------------------------------------------------ ledger
class Ledger:
    """<state_dir>/ledger.jsonl: one JSON object per line, seq-numbered and hash-chained. Append only."""

    def __init__(self, state_dir: str | Path):
        self.dir = Path(state_dir)
        self.path = self.dir / "ledger.jsonl"

    def scan(self) -> tuple[list[dict], int]:
        """Verified entries and the byte length they occupy. Only newline-terminated lines are committed; bytes after the last newline
        are a torn write and are ignored. Any committed line that is not JSON, or breaks the chain, hash or sequence, raises LedgerCorrupt."""
        if not self.path.exists():
            return [], 0
        raw = self.path.read_bytes()
        end = raw.rfind(b"\n") + 1
        out: list[dict] = []
        prev = GENESIS
        for i, line in enumerate(raw[:end].split(b"\n")[:-1]):
            try:
                e = json.loads(line)
            except ValueError:
                raise LedgerCorrupt(f"line {i + 1} is not JSON") from None
            if e.get("seq") != len(out) + 1 or e.get("prev") != prev or e.get("sha256") != _h(e):
                raise LedgerCorrupt(f"line {i + 1} breaks the hash chain")
            out.append(e)
            prev = e["sha256"]
        return out, end

    def entries(self) -> list[dict]:
        return self.scan()[0]

    def append(self, kind: str, data: dict) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            ents, good = self.scan()
            if self.path.exists() and good < self.path.stat().st_size:
                with open(self.path, "r+b") as f:  # discard only bytes that never became a committed entry
                    f.truncate(good)
            e = {"seq": len(ents) + 1, "prev": ents[-1]["sha256"] if ents else GENESIS, "ts": utc_now(), "kind": kind, "data": data}
            e["sha256"] = _h(e)
            line = (json.dumps(e, sort_keys=True) + "\n").encode()
            fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try:
                os.write(fd, line)
                os.fsync(fd)
            finally:
                os.close(fd)
            return e


# ------------------------------------------------------------------ replay: state is a function of the ledger
def replay(entries: list[dict]) -> dict[str, Any]:
    S: dict[str, Any] = {"campaigns": {}, "evidence": {}, "gates": [], "held": {}, "seq": 0, "head": GENESIS}
    C = S["campaigns"]
    for e in entries:
        k, d = e["kind"], e["data"]
        S["seq"], S["head"] = e["seq"], e["sha256"]
        if k == "campaign_imported":
            C[d["campaign_id"]] = {**d, "status": "completed", "objective": d.get("objective", "improve_playbook"), "jobs": {}, "blockers": [], "authorization": None}
        elif k == "evidence_assessed":
            S["evidence"][d["generation"]] = d
        elif k == "campaign_planned":
            C[d["campaign_id"]] = {**d, "status": "awaiting_authorization", "generations": [], "generations_run": 0, "end_reason": None,
                                   "jobs": {}, "blockers": [], "authorization": None}
            S["held"].pop(d["domain"], None)
        elif k == "campaign_authorized":
            C[d["campaign_id"]].update(status="authorized", authorization=d["authorization"])
        elif k == "campaign_started":
            C[d["campaign_id"]].update(status="running", identity=d["identity"], worker=d.get("worker"))
        elif k == "lane_deferred":
            C[d["campaign_id"]]["blockers"] = [d["reason"]]
        elif k == "generation_recorded":
            c = C[d["campaign_id"]]
            c["generations"].append(d["generation"])
            c["generations_run"] += 1
        elif k == "campaign_completed":
            C[d["campaign_id"]].update(status="completed", end_reason=d["end_reason"])
        elif k == "job_begun":
            jobs = C[d["campaign_id"]]["jobs"]
            jobs[d["job_id"]] = {"side_effecting": d["side_effecting"], "retries": jobs.get(d["job_id"], {}).get("retries", 0), "flagged": False, "requeued": False}
        elif k == "job_ended":
            C[d["campaign_id"]]["jobs"].pop(d["job_id"], None)
        elif k == "recovery":
            c = C[d["campaign_id"]]
            for j in d["requeued"]:
                c["jobs"][j].update(retries=c["jobs"][j]["retries"] + 1, requeued=True)
            for j in d["quarantined"]:
                c["jobs"].pop(j, None)
            for j in d["needs_reconciliation"]:
                c["jobs"][j]["flagged"] = True
            if d["needs_reconciliation"]:
                c["status"] = "needs_reconciliation"
                c["blockers"] = sorted(set(c["blockers"]) | {f"reconcile:{j}" for j in d["needs_reconciliation"]})
        elif k == "job_reconciled":
            c = C[d["campaign_id"]]
            c["jobs"].pop(d["job_id"], None)
            c["blockers"] = [b for b in c["blockers"] if b != f"reconcile:{d['job_id']}"]
            if not any(j["flagged"] for j in c["jobs"].values()):
                c["status"] = "running"
        elif k == "lane_held":
            S["held"][d["domain"]] = d
        elif k == "human_gate":
            S["gates"].append(d)
    return S


# ------------------------------------------------------------------ authorization (verified, never created, by the controller)
def check_authorization(auth: dict, campaign: dict, *, identity: dict, now: str | None = None) -> None:
    """Raise PermissionError unless `auth` is a usable grant for exactly this campaign charter."""
    if not isinstance(auth, dict):
        raise PermissionError("authorization must be an object")
    if auth.get("charter_sha256") != campaign["charter_sha256"]:
        raise PermissionError("authorization does not bind this campaign's charter hash")
    if auth.get("governance_sha256") != pc.GOVERNANCE_SHA:
        raise PermissionError("authorization was granted under different governance")
    if auth.get("scope") != SCOPE:
        raise PermissionError(f"authorization scope must be {SCOPE}")
    n = auth.get("budget_generations")
    if not isinstance(n, int) or not 1 <= n <= min(campaign["budget"], pc.GOVERNANCE["budget"]["max_generations_per_run"]):
        raise PermissionError("authorized budget exceeds the charter or the governance budget")
    if auth.get("kind") not in ("human", "fixture"):
        raise PermissionError("authorization kind must be human or fixture")
    if auth["kind"] == "fixture" and identity.get("mode") != "simulation":
        raise PermissionError("fixture authorizations are only valid in simulation mode")
    if not auth.get("authorized_by") or auth["authorized_by"] == identity.get("principal"):
        raise PermissionError("the controller's own principal cannot authorize a campaign")
    if auth.get("expires_at") and _ts(auth["expires_at"]) <= _ts(now or utc_now()):
        raise PermissionError("authorization expired")


def make_charter(domain: str, objective: str, *, budget: int, basis: list[dict], predecessor: str | None, hypothesis: dict | None = None,
                 addresses: list[str] | None = None) -> dict:
    if objective not in OBJECTIVES:
        raise ValueError(objective)
    if not 1 <= budget <= pc.GOVERNANCE["budget"]["max_generations_per_run"]:
        raise ValueError(f"budget {budget} outside governance 1..{pc.GOVERNANCE['budget']['max_generations_per_run']}")
    req = ["freeze criteria and hidden-test hashes before any arm", f"at least {pc.GOVERNANCE['floor']['min_pairs_champion']} matched pairs",
           "evaluator on a different runtime from the executor", "label every result with its evidence level"]
    if objective == "evaluator_repair":
        req += ["review every hidden test against the contract text; reject tests that assume unstated behaviour",
                "a repaired test set is a NEW frozen generation; old records stay unedited"]
    if objective == "baseline_exploration":
        req += ["protocol-only evidence can never promote", "no software-engineering champion is required"]
    return {"schema": "principal-campaign-charter/1", "domain": domain, "objective": objective, "budget_generations": budget, "predecessor": predecessor,
            "basis": basis, "hypothesis": hypothesis, "addresses": addresses or [], "scope": SCOPE, "governance_sha256": pc.GOVERNANCE_SHA,
            "requirements": req, "human_only": list(pc.GOVERNANCE["human_only"])}


def plan_actions(S: dict) -> list[dict]:
    """Pure: ledger state -> what each idle domain lane needs next. First matching rule per lane; other lanes are independent."""
    out: list[dict] = []
    for domain in pe.DOMAINS:
        lane = [c for c in S["campaigns"].values() if c["domain"] == domain]
        if any(c["status"] != "completed" for c in lane):
            continue  # one campaign per lane: it is planned, authorized, running or blocked already
        done = [c for c in lane if c["status"] == "completed"]
        if not done:
            out.append({"action": "plan_campaign", "domain": domain, "objective": "baseline_exploration", "basis": [],
                        "reason": "no recorded evidence for this domain; baseline exploration needs no software-engineering champion"})
            continue
        gens = [g for c in done for g in c["generations"]]
        positive = [g for g in gens if g["verdict"] in ev.POSITIVE]
        view = lambda g: S["evidence"].get(g["generation"]) or {"status": "unassessed", "generation": g["generation"]}  # noqa: E731
        covered = {a for c in done if c["objective"] == "evaluator_repair" for a in c.get("addresses", [])}
        defective = [g for g in positive if view(g)["status"] in ("invalidated", "degraded") and g["generation"] not in covered]
        missing = [g for g in positive if view(g)["status"] in ("unassessed", "unreadable")]
        basis = [{"generation": g["generation"], "status": view(g)["status"], "assessment_id": view(g).get("assessment_id"), "sha256": view(g).get("sha256")} for g in positive]
        if defective:
            out.append({"action": "plan_campaign", "domain": domain, "objective": "evaluator_repair", "basis": basis,
                        "addresses": [g["generation"] for g in defective],
                        "reason": "evidence is materially defective; evaluator repair comes before any new improvement campaign"})
        elif missing:
            out.append({"action": "hold_lane", "domain": domain, "generations": [g["generation"] for g in missing],
                        "reason": "positive verdicts without a valid evidence-quality assessment cannot count as improvement; lane held until assessed"})
        else:
            last = gens[-1]
            sig = ev.effective_signals(last["signals"], view(last))
            nxt = pc.decide(sig, {"generations_run": 0, "worker_status": "available", "isolated_evaluator_available": False, "mode": "exploratory_single_session"})
            out.append({"action": "plan_campaign", "domain": domain, "objective": "improve_playbook", "basis": basis,
                        "hypothesis": {"action": nxt["action"], "params": nxt["params"], "reason": nxt["reason"]},
                        "reason": "evidence is assessed; next objective follows the frozen decision rules applied to effective evidence"})
    return out


# ------------------------------------------------------------------ controller
class Controller:
    def __init__(self, state_dir: str | Path, evo_dir: str | Path, evidence_dir: str | Path | None = None, *, identity: dict | None = None,
                 store: FIESStore | None = None, mode: str = "real"):
        self.state_dir, self.evo_dir = Path(state_dir).resolve(), Path(evo_dir).resolve()
        if self.state_dir == self.evo_dir or self.evo_dir in self.state_dir.parents or self.state_dir in self.evo_dir.parents:
            raise ValueError("state directory must be separate from the immutable generation records")
        self.evidence_dir = Path(evidence_dir) if evidence_dir else self.evo_dir / "evidence-quality"
        self.identity = {"principal": "claude", "model_family": "claude", "runtime": "unspecified", "mode": mode, **(identity or {})}
        self.ledger, self.store = Ledger(self.state_dir), store

    # --- state / logging
    def state(self) -> dict:
        return replay(self.ledger.entries())

    def _log(self, kind: str, **data) -> dict:
        pc.check_write(self.ledger.path, [self.state_dir])
        e = self.ledger.append(kind, data)
        if self.store:
            self.store.record_event("principal_program.transition", {"seq": e["seq"], "kind": kind, "sha256": e["sha256"], "data": data},
                                    project_id="factory-self-improvement", run_id="principal-program")
        return e

    def _campaign(self, cid: str, *statuses: str) -> dict:
        c = self.state()["campaigns"].get(cid)
        if not c:
            raise KeyError(f"unknown campaign {cid}")
        if statuses and c["status"] not in statuses:
            raise ValueError(f"campaign {cid} is {c['status']}, needs {'/'.join(statuses)}")
        return c

    # --- import a finished campaign from the immutable records (read only)
    def import_campaign(self, campaign_id: str, domain: str, generations: list[str]) -> dict:
        S = self.state()
        if campaign_id in S["campaigns"]:
            return S["campaigns"][campaign_id]
        gens = []
        for g in generations:
            raw = (self.evo_dir / g / "decision.json").read_bytes()
            d = json.loads(raw)
            gens.append({"generation": g, "decision_sha256": pe.sha(raw), "verdict": d["signals"]["verdict"], "action": d["decision"]["action"],
                         "delta": d["signals"]["delta"], "independent": d["signals"]["independent"], "experiment_id": d.get("experiment_id"), "signals": d["signals"]})
        if not gens or gens[-1]["action"] != "stop_budget":
            raise ValueError("campaign is not complete: its last recorded decision is not stop_budget")
        budget = pc.GOVERNANCE["budget"]["max_generations_per_run"]
        self._log("campaign_imported", campaign_id=campaign_id, domain=domain, objective="improve_playbook", generations=gens, generations_run=len(gens),
                  budget=budget, end_reason="stop_budget", identity=self.identity, source="git-record", charter_sha256=None, predecessor=None)
        return self.state()["campaigns"][campaign_id]

    # --- evidence: re-read assessments, log only changes
    def assess_evidence(self) -> list[dict]:
        S, changed = self.state(), []
        for c in S["campaigns"].values():
            for g in c["generations"]:
                v = ev.effective(self.evidence_dir, g["generation"])
                cur = S["evidence"].get(g["generation"])
                key = (v["status"], v["sha256"])
                if ((cur["status"], cur["sha256"]) if cur else ("unassessed", None)) != key:
                    rec = {k: v[k] for k in ("generation", "status", "counts_as_improvement", "assessment_id", "sha256", "reason", "effective")}
                    rec["assessor_family"] = (v.get("assessor") or {}).get("model_family")
                    rec["frozen_decision_sha256"] = g["decision_sha256"]
                    changed.append(self._log("evidence_assessed", **rec))
        return changed

    # --- one planning pass
    def tick(self) -> dict:
        self.recover()
        self.assess_evidence()
        done = []
        for a in plan_actions(self.state()):
            if a["action"] == "hold_lane":
                held = self.state()["held"].get(a["domain"])
                if not held or held["generations"] != a["generations"]:
                    self._log("lane_held", domain=a["domain"], generations=a["generations"], reason=a["reason"])
                    done.append(a)
            else:
                done.append(self._plan(a))
        return {"actions": done, "state": self.summary()}

    def _plan(self, a: dict) -> dict:
        S = self.state()
        cid = f"camp-{len(S['campaigns']) + 1:03d}"
        pred = next((c["campaign_id"] for c in reversed(list(S["campaigns"].values())) if c["domain"] == a["domain"] and c["status"] == "completed"), None)
        charter = make_charter(a["domain"], a["objective"], budget=DEFAULT_BUDGET[a["objective"]], basis=a["basis"], predecessor=pred,
                               hypothesis=a.get("hypothesis"), addresses=a.get("addresses"))
        sha = pe.sha(json.dumps(charter, sort_keys=True))
        self._log("campaign_planned", campaign_id=cid, domain=a["domain"], objective=a["objective"], budget=charter["budget_generations"],
                  charter=charter, charter_sha256=sha, predecessor=pred, addresses=charter["addresses"], identity=self.identity, reason=a["reason"])
        self._log("human_gate", gate="campaign_authorization", campaign_id=cid, reason="a new campaign needs a separate authorization that binds its charter hash")
        return {**a, "campaign_id": cid, "charter_sha256": sha}

    # --- authorization / start / generations
    def authorize(self, campaign_id: str, auth: dict) -> dict:
        c = self._campaign(campaign_id, "awaiting_authorization")
        check_authorization(auth, c, identity=self.identity)
        return self._log("campaign_authorized", campaign_id=campaign_id, authorization={**auth, "label": "fixture" if auth["kind"] == "fixture" else "human"})

    def start_campaign(self, campaign_id: str, *, worker_status: str = "available", fallback_workers: list[dict] | None = None) -> dict:
        c = self._campaign(campaign_id, "authorized")
        worker = None
        if worker_status != "available":  # the frozen decision rules pick between switching executor and deferring this lane
            d = pc.decide(None, {"worker_status": worker_status, "fallback_workers": fallback_workers or [], "mode": "exploratory_single_session"})
            if d["action"] == "defer_lane_start_other_domain":
                return self._log("lane_deferred", campaign_id=campaign_id, reason="paused_worker_unavailable")
            worker = d["params"].get("worker")
        return self._log("campaign_started", campaign_id=campaign_id, identity=self.identity, worker=worker)

    def can_run_generation(self, campaign_id: str) -> bool:
        c = self._campaign(campaign_id)
        a = c.get("authorization") or {}
        return c["status"] == "running" and c["generations_run"] < min(c["budget"], a.get("budget_generations", 0))

    def record_generation(self, campaign_id: str, decision_path: str | Path) -> dict:
        c = self._campaign(campaign_id)
        if c["status"] == "completed":
            raise BudgetSpent(f"{campaign_id} is completed ({c['end_reason']}); a successor needs its own authorized charter")
        c = self._campaign(campaign_id, "running")
        if not self.can_run_generation(campaign_id):
            raise BudgetSpent(f"{campaign_id} has no budget left; a successor needs its own authorized charter")
        raw = Path(decision_path).read_bytes()
        d = json.loads(raw)
        g = {"generation": d["generation"], "decision_sha256": pe.sha(raw), "verdict": d["signals"]["verdict"], "action": d["decision"]["action"],
             "delta": d["signals"]["delta"], "independent": d["signals"]["independent"], "experiment_id": d.get("experiment_id"), "signals": d["signals"]}
        self._log("generation_recorded", campaign_id=campaign_id, generation=g)
        c = self._campaign(campaign_id)
        limit = min(c["budget"], c["authorization"]["budget_generations"])
        if c["generations_run"] >= limit or g["action"] == "stop_budget":
            self._log("campaign_completed", campaign_id=campaign_id, end_reason="stop_budget")
        return self._campaign(campaign_id)

    # --- interruption and recovery
    def begin_job(self, campaign_id: str, job_id: str, *, side_effecting: bool) -> dict:
        self._campaign(campaign_id, "running")
        return self._log("job_begun", campaign_id=campaign_id, job_id=pe._safe(job_id, "job id"), side_effecting=bool(side_effecting))

    def end_job(self, campaign_id: str, job_id: str, outcome: str) -> dict:
        return self._log("job_ended", campaign_id=campaign_id, job_id=job_id, outcome=outcome)

    def recover(self) -> list[dict]:
        """After a restart: side-effecting jobs left open are NOT re-run (they may have changed the world); they block only their campaign.
        Other open jobs are requeued once, then quarantined and counted as missing."""
        out = []
        for c in self.state()["campaigns"].values():
            req, quar, rec = [], [], []
            for j, meta in c["jobs"].items():
                if meta["flagged"] or meta["requeued"]:
                    continue
                if meta["side_effecting"]:
                    rec.append(j)
                elif pc.decide(None, {"job_failed": True, "retries": meta["retries"]})["action"] == "retry_failed_job":
                    req.append(j)
                else:
                    quar.append(j)
            if req or quar or rec:
                out.append(self._log("recovery", campaign_id=c["campaign_id"], requeued=req, quarantined=quar, needs_reconciliation=rec))
        return out

    def reconcile(self, campaign_id: str, job_id: str, resolution: str, by: str) -> dict:
        if resolution not in ("completed", "not_started", "abandoned") or not by or by == self.identity["principal"]:
            raise PermissionError("reconciliation needs a resolution and a reviewer other than the controller's own principal")
        return self._log("job_reconciled", campaign_id=campaign_id, job_id=job_id, resolution=resolution, by=by)

    # --- human-only actions are recorded, never done
    def attempt(self, action: str, reason: str = "") -> dict:
        try:
            pc.authorize(action)
        except PermissionError as ex:
            self._log("human_gate", gate=action, reason=reason or str(ex))
            return {"performed": False, "needs": "human approval", "action": action}
        return {"performed": False, "action": action, "note": "allowed in principle; the controller performs no generation work itself"}

    # --- reporting
    def summary(self) -> dict:
        S = self.state()
        fam = {e.get("assessor_family") for e in S["evidence"].values()} - {None, self.identity["model_family"]}
        return {"mode": self.identity["mode"], "ledger_seq": S["seq"], "ledger_head": S["head"], "identity": self.identity,
                "independence": "cross_family_review_present" if fam else "same_model_family", "limits": LIMITS,
                "campaigns": {k: {f: c.get(f) for f in ("domain", "objective", "status", "generations_run", "budget", "end_reason", "blockers")} for k, c in S["campaigns"].items()},
                "held_lanes": {d: h["generations"] for d, h in S["held"].items()},
                "human_gates_open": [g for g in S["gates"] if g.get("campaign_id") in S["campaigns"] and S["campaigns"][g["campaign_id"]]["status"] == "awaiting_authorization"],
                "evidence": {g: e["status"] for g, e in sorted(S["evidence"].items())}}

    def dashboard_campaign(self) -> dict:
        """The `campaign` block of the existing dashboard schema. Facts from the ledger only."""
        S = self.state()
        cs = list(S["campaigns"].values())
        by = lambda st: [c for c in cs if c["status"] == st]  # noqa: E731
        blockers = [f"{c['campaign_id']}: {b}" for c in cs for b in c["blockers"]] + [f"{d} lane held: evidence assessment pending for {', '.join(h['generations'])}" for d, h in S["held"].items()]
        state = ("paused" if not cs else "blocked" if by("needs_reconciliation") or S["held"] else "running" if by("running") else "paused" if by("awaiting_authorization") or by("authorized") else "completed")
        counted = sum(1 for e in S["evidence"].values() if e["status"] == "valid" and e["counts_as_improvement"])
        return {"phase": f"program: {len(by('completed'))} campaign(s) completed, {len(by('awaiting_authorization'))} awaiting authorization, {len(by('running'))} running",
                "checkpoint": f"ledger-{S['seq']:04d}", "state": state,
                "next_hypothesis": "awaiting human authorization of planned campaigns" if by("awaiting_authorization") else None,
                "outcome": f"{counted} generation(s) count as improvement evidence; mode={self.identity['mode']}", "blockers": blockers[:20]}

    def publish(self, publish_dir: str | Path) -> dict | None:
        from . import principal_dashboard_publish as dpub
        try:
            return dpub.refresh_campaign(publish_dir, self.dashboard_campaign(), trigger=f"program:{self.state()['seq']}")
        except Exception as ex:  # noqa: BLE001 - a failed publish must show as stale, never as fresh
            dpub.mark_stale(publish_dir, f"{type(ex).__name__}: {ex}")
            return None


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="principal_program", description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["import", "tick", "status", "authorize", "publish"])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--evo-dir", default=str(Path(__file__).resolve().parent / "seed" / "principal-profiles" / "evolution"))
    ap.add_argument("--evidence-dir")
    ap.add_argument("--campaign")
    ap.add_argument("--domain", default=SE)
    ap.add_argument("--generations", nargs="*", default=[])
    ap.add_argument("--auth-file")
    ap.add_argument("--publish-dir")
    a = ap.parse_args(argv)
    c = Controller(a.state_dir, a.evo_dir, a.evidence_dir)
    if a.cmd == "import":
        out = c.import_campaign(a.campaign, a.domain, a.generations)
        out = {k: out[k] for k in ("campaign_id", "status", "generations_run", "end_reason")}
    elif a.cmd == "tick":
        out = c.tick()
    elif a.cmd == "authorize":
        out = c.authorize(a.campaign, json.loads(Path(a.auth_file).read_text(encoding="utf-8")))
    elif a.cmd == "publish":
        out = c.publish(a.publish_dir)
    else:
        out = c.summary()
    print(json.dumps(out, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
