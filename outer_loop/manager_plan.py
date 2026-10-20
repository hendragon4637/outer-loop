"""
The manager's deterministic half (Level 7 plan, Gate 3 / "Manager runbook (L5)").

    "Code gathers facts, the LLM judges and explains, and an allowlist limits
     actions."

``collect`` is the one ``ol_snapshot`` call a manager session makes instead of
twenty: per-project state with stable reason codes. ``plan`` is a pure function
from a snapshot to the actions the alert catalogue prescribes -- the manager
session explains and, for ``execute`` actions, carries them out through the
allowlisted tools. Nothing in ``plan`` has side effects, so ``--plan-only`` is
simply "print what plan returned"; recorded snapshot fixtures
(manager_fixtures/*.json) are the golden set for the manager.

Autonomy gating (assisted is the default):

* assisted   - every state change is a **proposal** you approve;
* unattended - an ``execute`` row actually executes only when its catalogue
  ``requires`` hold. Requirements are checked here, in code:
  ``pilot`` (project is on the pilot list), ``not_paused`` (no PAUSE file),
  ``rails_green`` (not paused, no stale locks, project breaker closed, daily
  budget not exhausted, fewer than ``wip_cap`` runs in flight). A tripped rail
  turns the action into a proposal (``downgraded_by`` names why). Rows marked
  ``safe`` only reduce activity (pause, freeze) and are never downgraded.

What this module cannot do: it cannot make a Desktop session read the
catalogue, and it cannot see scheduler state by itself (``triggers`` rows are
handed in by the manager from list_triggers).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from . import backlog_graph, flags, git_ops, judge_replay, policy_lifecycle, rails, review as review_mod

CATALOGUE_PATH = Path(__file__).parent / "playbooks" / "alert_catalogue.json"
FIXTURES_DIR = Path(__file__).parent / "manager_fixtures"
MANAGER_DIR = "manager"

# Every action a catalogue row may name. Anything else is refused at load time:
# the allowlist lives in code, not in a prompt.
ALLOWED_ACTIONS = {
    "kill_run": "release the project's run lock as a timeout (feeds the breaker); the device-side process is ended by wall-clock enforcement",
    "pause_project": "stop scheduling this project (write PAUSE-for-project note; proposal only today)",
    "pause_all": "write the global PAUSE file (rails.pause)",
    "freeze_lessons": "stop lesson activation by gate or dream (policy_lifecycle.freeze)",
    "start_drafting": "delegated: the session calls start_backlog_draft for the pilot project",
    "queue_morning_review": "delegated: rank findings for the morning review",
    "classify_failure": "delegated: classify a scheduler failure as infra or prompt",
    "propose_change": "delegated: write a proposal (connector, skill or config)",
    "notify_operator": "delegated: put it at the top of the digest",
}
EXECUTABLE_HERE = {"kill_run", "pause_all", "freeze_lessons"}
CLASSES = ("propose", "execute", "escalate", "none")
REQUIRES = ("pilot", "not_paused", "rails_green")
DEFAULT_STALE_BACKLOG_DAYS = 14
LOW_CONFIDENCE = 0.6


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        d = datetime.fromisoformat(ts)
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# catalogue
# ---------------------------------------------------------------------------

def load_catalogue(path: Optional[Path] = None) -> dict[str, Any]:
    cat = json.loads(Path(path or CATALOGUE_PATH).read_text())
    seen = set()
    for row in cat["alerts"]:
        if row["id"] in seen:
            raise ValueError(f"duplicate alert id {row['id']}")
        seen.add(row["id"])
        for mode in ("assisted", "unattended"):
            r = row[mode]
            if r["action"] not in ALLOWED_ACTIONS:
                raise ValueError(f"{row['id']}/{mode}: action {r['action']!r} is not on the allowlist {sorted(ALLOWED_ACTIONS)}")
            if r["class"] not in CLASSES:
                raise ValueError(f"{row['id']}/{mode}: class {r['class']!r} not in {CLASSES}")
            bad = [x for x in r.get("requires", []) if x not in REQUIRES]
            if bad:
                raise ValueError(f"{row['id']}/{mode}: unknown requirement {bad}")
        if row["assisted"]["class"] == "execute":
            raise ValueError(f"{row['id']}: assisted mode may only propose, escalate or do nothing")
    return cat


def render_catalogue_md(cat: dict[str, Any]) -> str:
    """The table the playbooks link to (generated so it cannot drift from the JSON)."""
    lines = [
        "# Alert catalogue", "", f"{cat['principle']}", "",
        "| Situation | Detected by | Assisted action | Unattended action (pilot, rails green) |",
        "|---|---|---|---|",
    ]
    for r in cat["alerts"]:
        a, u = r["assisted"], r["unattended"]
        lines.append(f"| {r['situation']} | {r['detected_by']} | {a['note']} (`{a['action']}`, {a['class']}) | {u['note']} (`{u['action']}`, {u['class']}) |")
    lines += ["", "Allowed actions: " + ", ".join(f"`{k}`" for k in ALLOWED_ACTIONS), ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# snapshot  (ol_snapshot)
# ---------------------------------------------------------------------------

def _handled_path(ws: Path) -> Path:
    return ws / git_ops.OUTER_LOOP_DIR / MANAGER_DIR / "handled_observations.json"


def mark_observations_handled(base_dir: Path, project_id: str, ids: Iterable[str]) -> None:
    ws = Path(base_dir) / "workspace" / project_id
    p = _handled_path(ws)
    cur = set(json.loads(p.read_text())) if p.is_file() else set()
    git_ops.write_and_commit_outer_loop_files(
        ws, {f"{MANAGER_DIR}/handled_observations.json": git_ops.dump_json(sorted(cur | set(ids)))}, message="outer-loop: manager handled observations"
    )


def kill_attempts(base_dir: Path) -> dict[str, int]:
    """Per-project count of manager kills since the last clean promotion
    (stored by rails.py so ``release_run(outcome='promoted')`` can reset it)."""
    return rails.kill_attempts(Path(base_dir))


def _backlog_counts(base_dir: Path, pid: str, now: datetime) -> dict[str, Any]:
    try:
        from . import status as status_mod

        cols = status_mod.get_backlog_kanban(base_dir, pid)["columns"]
        todo = cols["todo"]
        ages = [(now - d).total_seconds() / 3600 for e in todo if (d := _parse(e.get("created_at")))]
        return {"todo": len(todo), "in_progress": len(cols["in_progress"]), "failed": len(cols["failed"]), "done": len(cols["done"]), "oldest_todo_age_h": max(ages) if ages else None}
    except Exception as exc:  # noqa: BLE001 - a snapshot must not fail on one project
        entries = backlog_graph.list_backlog(base_dir, pid)
        return {"todo": len(entries), "in_progress": 0, "failed": 0, "done": 0, "oldest_todo_age_h": None, "error": str(exc)[:120]}


def _pending_reviews(base_dir: Path, pid: str) -> list[dict[str, Any]]:
    from . import status as status_mod

    ws = Path(base_dir) / "workspace" / pid
    audits = [a for a in status_mod.list_audits_for_project(base_dir, pid) if a["status"] == "finished"]
    if not audits:
        return []
    aid = audits[0]["audit_id"]
    fpath = ws / git_ops.OUTER_LOOP_DIR / "audits" / aid / "findings.json"
    out = []
    for f in json.loads(fpath.read_text()):
        crit = f.get("acceptance_criterion_id")
        if not review_mod.reviews_for_criterion(ws, crit, scope_id=aid):
            out.append({"audit_id": aid, "criterion_id": crit, "verdict": f.get("verdict") or ("pass" if f.get("pass") else "fail"), "confidence": f.get("confidence")})
    return out


def collect(base_dir: Path, *, now: Optional[datetime] = None, triggers: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """The ``ol_snapshot``: everything the catalogue's detectors need."""
    base_dir = Path(base_dir)
    now = now or _now()
    rs = rails.snapshot(base_dir)
    cfg = rails.config()
    locks = {l["project_id"]: l for l in rails.active_locks(base_dir, include_stale=True) if l.get("project_id") not in rails.RESERVED_PROJECTS}
    ka = kill_attempts(base_dir)
    projects: dict[str, Any] = {}
    for pid, p in rs["projects"].items():
        ws = base_dir / "workspace" / pid
        lock = locks.get(pid)
        started = _parse(lock.get("started_at")) if lock else None
        handled = set(json.loads(_handled_path(ws).read_text())) if _handled_path(ws).is_file() else set()
        esc = [
            {"observation_id": o["observation_id"], "summary": o["summary"][:200], "logged_at": o.get("logged_at")}
            for o in backlog_graph.list_observations(base_dir, pid)
            if o["summary"].lstrip().upper().startswith("ESCALATION") and o["observation_id"] not in handled
        ]
        try:
            rounds = judge_replay.rounds_status(base_dir, pid)
            hist = rounds.get("history") or []
            judge = {"rounds": len(hist), "last_ok": hist[-1]["ok"] if hist else None, "kappa": hist[-1]["kappa"] if hist else None, "failed": hist[-1]["failed"] if hist else []}
        except Exception:  # noqa: BLE001
            judge = {"rounds": 0, "last_ok": None, "kappa": None, "failed": []}
        projects[pid] = {
            "admit": p["admit"], "reasons": p["reasons"], "breaker": p["breaker"], "active_run": p["active_run"],
            "lock": ({"run_number": lock.get("run_number"), "age_s": (now - started).total_seconds() if started else None, "stale": bool(lock.get("stale"))} if lock else None),
            "kill_attempts": int(ka.get(pid, 0)),
            "backlog": _backlog_counts(base_dir, pid, now),
            "escalation_observations": esc,
            "pending_reviews": _pending_reviews(base_dir, pid),
            "judge": judge,
        }
    budget = rs["budget"]
    exhausted = []
    if budget["limits"]["runs"] and budget["used"]["runs"] >= budget["limits"]["runs"]:
        exhausted.append("runs")
    if budget["limits"]["harness_seconds"] and budget["used"]["harness_seconds"] >= budget["limits"]["harness_seconds"]:
        exhausted.append("harness_seconds")
    if budget["limits"]["est_tokens"] and budget["used"]["est_tokens"] >= budget["limits"]["est_tokens"]:
        exhausted.append("est_tokens")
    return {
        "schema": 1, "at": now.isoformat(), "paused": rs["paused"], "lessons_frozen": policy_lifecycle.frozen(base_dir),
        "wip": rs["wip"], "wallclock_s": cfg["run_wallclock_s"], "stale_locks": rs["stale_locks"],
        "budget": {**budget, "exhausted": exhausted}, "decision": rs["decision"], "reasons": rs["reasons"],
        "projects": projects, "triggers": triggers or [],
    }


# ---------------------------------------------------------------------------
# plan  (pure)
# ---------------------------------------------------------------------------

def _detect(snap: dict[str, Any], *, stale_backlog_days: float) -> list[tuple[str, Optional[str], dict[str, Any]]]:
    """(alert_id, project|None, evidence) in severity order."""
    found: list[tuple[str, Optional[str], dict[str, Any]]] = []
    if snap["budget"].get("exhausted"):
        found.append(("BUDGET_CAP", None, {"exhausted": snap["budget"]["exhausted"], "used": snap["budget"]["used"]}))
    for pid, p in sorted(snap["projects"].items()):
        lock = p.get("lock")
        if lock and (lock.get("stale") or (lock.get("age_s") or 0) > snap.get("wallclock_s", 4 * 3600)):
            found.append(("RUN_STUCK", pid, {"run_number": lock.get("run_number"), "age_s": lock.get("age_s"), "stale": lock.get("stale"), "kill_attempts": p.get("kill_attempts", 0)}))
    for pid, p in sorted(snap["projects"].items()):
        if p["breaker"].get("open"):
            found.append(("REPEATED_FAILURES", pid, {"consecutive_failures": p["breaker"].get("consecutive_failures"), "reopens_at": p["breaker"].get("reopens_at")}))
    for pid, p in sorted(snap["projects"].items()):
        j = p.get("judge") or {}
        if j.get("last_ok") is False:
            found.append(("JUDGE_BELOW_BAR", pid, {"kappa": j.get("kappa"), "failed": j.get("failed")}))
    for t in snap.get("triggers") or []:
        lr = (t.get("last_run") or {}).get("status")
        if t.get("enabled", True) and lr and lr not in ("SUCCEEDED", "RUNNING"):
            found.append(("SCHEDULER_NON_SUCCESS", None, {"trigger": t.get("name") or t.get("id"), "status": lr, "error": (t.get("last_run") or {}).get("error")}))
    for pid, p in sorted(snap["projects"].items()):
        if p.get("escalation_observations"):
            found.append(("ESCALATION_OBSERVATION", pid, {"observations": [o["observation_id"] for o in p["escalation_observations"]]}))
    for pid, p in sorted(snap["projects"].items()):
        if p.get("pending_reviews"):
            found.append(("FINDINGS_AWAITING_REVIEW", pid, {"count": len(p["pending_reviews"])}))
    for pid, p in sorted(snap["projects"].items()):
        b = p.get("backlog") or {}
        stale = b.get("oldest_todo_age_h") is not None and b["oldest_todo_age_h"] > stale_backlog_days * 24
        if b.get("in_progress", 0) == 0 and (b.get("todo", 0) == 0 or stale):
            found.append(("BACKLOG_EMPTY", pid, {"todo": b.get("todo", 0), "oldest_todo_age_h": b.get("oldest_todo_age_h")}))
    return found


def _classify_failure(evidence: dict[str, Any]) -> str:
    text = f"{evidence.get('status', '')} {evidence.get('error', '')}".lower()
    return "infra" if any(w in text for w in ("timeout", "network", "rate limit", "429", "503", "connection", "sleep", "skipped", "missed")) else "prompt"


def _rails_status(snap: dict[str, Any], pid: Optional[str], pilot: set[str]) -> dict[str, bool]:
    p = (snap["projects"].get(pid) or {}) if pid else {}
    unmet = {
        "not_paused": snap.get("paused") is None,
        "pilot": bool(pid) and pid in pilot,
    }
    green = (
        snap.get("paused") is None
        and not snap.get("stale_locks")
        and not (p.get("breaker") or {}).get("open")
        and not snap["budget"].get("exhausted")
        and snap["wip"]["active"] < 3  # plan: fewer than 3 runs in flight
    )
    unmet["rails_green"] = bool(green)
    return unmet


def plan(snap: dict[str, Any], *, mode: str = "assisted", pilot: Iterable[str] = (), catalogue: Optional[dict[str, Any]] = None, stale_backlog_days: float = DEFAULT_STALE_BACKLOG_DAYS) -> dict[str, Any]:
    """Actions for one snapshot. Pure and deterministic."""
    if mode not in ("assisted", "unattended"):
        raise ValueError("mode must be 'assisted' or 'unattended'")
    cat = catalogue or load_catalogue()
    rows = {r["id"]: r for r in cat["alerts"]}
    pilot_set = set(pilot)
    actions: list[dict[str, Any]] = []
    for alert_id, pid, ev in _detect(snap, stale_backlog_days=stale_backlog_days):
        row = rows[alert_id]
        spec = dict(row[mode])
        cls, action, notes = spec["class"], spec["action"], spec.get("note", "")
        downgraded: list[str] = []
        if mode == "unattended":
            if alert_id == "RUN_STUCK" and ev.get("kill_attempts", 0) >= 1:
                cls, action, notes = "escalate", "notify_operator", "already killed once; escalating instead of killing again"
            if cls == "execute" and not spec.get("safe"):
                st = _rails_status(snap, pid, pilot_set)
                # killing a stuck run is judged without the lock/WIP conditions that the stuck run itself causes
                needed = [r for r in spec.get("requires", []) if not (alert_id == "RUN_STUCK" and r == "rails_green")]
                downgraded = [r for r in needed if not st.get(r, False)]
                if downgraded:
                    cls = "propose"
                    notes = f"downgraded to a proposal: {', '.join(downgraded)} not satisfied"
        a: dict[str, Any] = {"alert": alert_id, "project": pid, "class": cls, "action": action, "note": notes, "evidence": ev, "downgraded_by": downgraded}
        if alert_id == "SCHEDULER_NON_SUCCESS":
            a["classification"] = _classify_failure(ev)
        if alert_id == "FINDINGS_AWAITING_REVIEW":
            pr = snap["projects"][pid]["pending_reviews"]
            a["ranked"] = [
                f"{r['audit_id']}/{r['criterion_id']}"
                for r in sorted(pr, key=lambda r: (r["verdict"] != "unknown", not (r.get("confidence") is not None and r["confidence"] < LOW_CONFIDENCE), str(r["criterion_id"])))
            ]
        actions.append(a)
    return {
        "decision": "ACTIONS" if actions else "NO_ACTION", "mode": mode, "pilot": sorted(pilot_set), "actions": actions,
        "reasons": [] if actions else (["PAUSED"] if snap.get("paused") else ["HEALTHY"]),
    }


def summarize(p: dict[str, Any]) -> list[str]:
    """Compact "alert/project -> class action" lines (fixtures compare these)."""
    return [f"{a['alert']}:{a['project'] or '*'}->{a['class']}:{a['action']}" for a in p["actions"]]


# ---------------------------------------------------------------------------
# executing the few actions that live in code
# ---------------------------------------------------------------------------

def execute(base_dir: Path, action: dict[str, Any]) -> dict[str, Any]:
    """Carry out one planned ``execute`` action that is implemented in code;
    anything else is reported as delegated to the manager session's tools."""
    name, pid = action["action"], action.get("project")
    if action["class"] != "execute":
        return {"executed": False, "reason": f"class is {action['class']!r}; only `execute` actions run"}
    if name not in ALLOWED_ACTIONS:
        return {"executed": False, "reason": "not on the allowlist"}
    base_dir = Path(base_dir)
    if name == "pause_all":
        return {"executed": True, "result": rails.pause(base_dir, reason=f"manager: {action.get('alert')}")}
    if name == "freeze_lessons":
        return {"executed": True, "result": policy_lifecycle.freeze(base_dir, f"manager: {action.get('alert')}")}
    if name == "kill_run":
        if not pid:
            return {"executed": False, "reason": "kill_run needs a project"}
        ka = kill_attempts(base_dir)
        if ka.get(pid, 0) >= 1:
            return {"executed": False, "reason": "already killed once; escalate instead"}
        rails.bump_kill_attempts(base_dir, pid)
        # Level 7 review C2: terminate the run's registered process groups
        # first, then free the lock (the lock used to be the only thing freed,
        # so the harness kept running with the run "released").
        killed = rails.kill_children(base_dir, pid) if flags.enabled("OUTER_LOOP_L7_REAL_KILL") else []
        released = rails.release_run(base_dir, pid, outcome="timeout", detail="manager: killed stuck run")
        return {"executed": True, "result": {"released": released, "killed_process_groups": killed}}
    return {"executed": False, "delegated": name, "reason": ALLOWED_ACTIONS[name]}


def execute_verified(
    base_dir: Path, action: dict[str, Any], *, mode: str = "unattended", pilot: Iterable[str] = (),
    triggers: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """``execute`` for an action dict that came from a caller (Level 7 review
    C1): the caller's dict is never trusted. The current snapshot is
    re-planned here, and only an action the plan *right now* prescribes with
    ``class == "execute"`` (same alert, project and action) runs -- using the
    server's own copy of it. A caller cannot upgrade a proposal to an
    execute, name another project, or replay a stale plan."""
    if not flags.enabled("OUTER_LOOP_L7_VERIFIED_EXECUTE"):
        return execute(base_dir, action)
    base_dir = Path(base_dir)
    try:
        want = (action.get("alert"), action.get("project"), action.get("action"))
    except AttributeError:
        return {"executed": False, "reason": "action must be an object"}
    snap = collect(base_dir, triggers=triggers)
    planned = plan(snap, mode=mode, pilot=list(pilot))
    for a in planned["actions"]:
        if (a["alert"], a["project"], a["action"]) == want and a["class"] == "execute":
            out = execute(base_dir, a)
            out["verified_against_snapshot_at"] = snap.get("at")
            return out
    return {
        "executed": False,
        "reason": "not prescribed as `execute` by the current plan (re-planned server-side in "
        f"{mode} mode); call manager_plan again and use what it returns",
        "snapshot_at": snap.get("at"),
    }


# ---------------------------------------------------------------------------
# fixtures (the manager's golden set)
# ---------------------------------------------------------------------------

def load_fixtures(directory: Optional[Path] = None) -> list[dict[str, Any]]:
    d = Path(directory or FIXTURES_DIR)
    return [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))]


def run_fixture(fx: dict[str, Any], catalogue: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Plan a fixture in each mode it declares; returns {mode: {'got', 'want', 'ok'}}."""
    out = {}
    for mode, want in fx["expect"].items():
        got = summarize(plan(fx["snapshot"], mode=mode, pilot=fx.get("pilot", []), catalogue=catalogue))
        out[mode] = {"got": got, "want": want, "ok": got == want}
    return out
