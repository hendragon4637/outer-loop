"""
What a scheduled Desktop session should do next in the calibration projects.

The learning loop is a chain of small steps, each done by a fresh session: grade one
replay task, conclude a gate, start the next gate, propose a dream, approve it. A
session that does not know the state would have to guess, so this module reads the
state (golden cases, replays, benefit gates, dream runs) and returns an ordered list
of concrete next actions. It changes nothing.

Order: grade (finish what is open) -> conclude a fully graded gate -> start a gate
-> approve a dream that is ready -> re-measure the judge on the train split when the
lessons changed since the last train replay -> try the dream.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from . import benefit_gate, dream, git_ops, golden_labels, judge_replay, policy_lifecycle as lc


def _replay_headers(ws: Path) -> list[dict[str, Any]]:
    d = ws / git_ops.OUTER_LOOP_DIR / judge_replay.REPLAY_DIR
    out = []
    if d.is_dir():
        for p in sorted(d.iterdir()):
            f = p / "replay.json"
            if f.is_file():
                out.append(json.loads(f.read_text()))
    return sorted(out, key=lambda h: h["created_at"])


def projects(base_dir: Path) -> list[str]:
    root = Path(base_dir) / "workspace"
    return sorted(p.name for p in root.iterdir() if p.is_dir() and lc.is_calibration(p.name)) if root.is_dir() else []


def queue(base_dir: Path, project_ids: Optional[list[str]] = None) -> dict[str, Any]:
    base_dir = Path(base_dir)
    actions: list[dict[str, Any]] = []
    for pid in project_ids or projects(base_dir):
        ws = base_dir / "workspace" / pid
        if not ws.is_dir() or not golden_labels.load_cases(base_dir, pid):
            continue
        runs = dream.status(base_dir, pid).get("runs", [])
        gates = benefit_gate.list_gates(base_dir, pid)
        gate_replays = {g[arm]["replay_id"] for g in gates for arm in ("base", "cand")}
        grade: list[dict[str, Any]] = []
        conclude: list[dict[str, Any]] = []
        start: list[dict[str, Any]] = []
        approve: list[dict[str, Any]] = []
        busy = False
        for g in gates:
            if g.get("status") != "pending":
                continue
            busy = True
            pend = [judge_replay.progress(base_dir, pid, g[arm]["replay_id"]) for arm in ("base", "cand")]
            for pr in pend:
                if pr["pending"] > 0:
                    grade.append({"do": "grade", "project_id": pid, "replay_id": pr["replay_id"], "pending": pr["pending"], "of": pr["total"], "why": f"gate {g['gate_id']} ({g['split']})"})
            if all(pr["pending"] == 0 for pr in pend):
                run = next((r for r in runs if r.get("select_gate") == g["gate_id"] or r.get("test_gate") == g["gate_id"]), None)
                if run:
                    conclude.append({"do": "dream_gate_conclude", "project_id": pid, "key": run["key"], "final": run.get("test_gate") == g["gate_id"], "why": "both replays fully graded"})
                else:
                    conclude.append({"do": "human", "project_id": pid, "why": f"gate {g['gate_id']} belongs to no dream; decide it with `outer-loop lessons gate-decide`"})
        for h in _replay_headers(ws):
            if h["replay_id"] in gate_replays:
                continue
            pr = judge_replay.progress(base_dir, pid, h["replay_id"])
            if pr["pending"] > 0:
                busy = True
                grade.append({"do": "grade", "project_id": pid, "replay_id": h["replay_id"], "pending": pr["pending"], "of": pr["total"], "why": f"{h['split']} replay"})
        for r in runs:
            if r["status"] == "proposed" and not r.get("select_gate"):
                start.append({"do": "dream_gate_start", "project_id": pid, "key": r["key"], "final": False, "trials": dream.gate_trials(), "why": "proposed dream has no select gate"})
                busy = True
            elif r["status"] == "select_passed" and not r.get("test_gate"):
                start.append({"do": "dream_gate_start", "project_id": pid, "key": r["key"], "final": True, "trials": dream.gate_trials(), "why": "select passed, test gate not started"})
                busy = True
            elif r["status"] == "ready_for_approval":
                approve.append({"do": "dream_finalize_auto", "project_id": pid, "key": r["key"], "why": "passed select and test gates; use a session id different from the proposer's", "proposer_session": r.get("session_id")})
                busy = True
        actions += grade + conclude + start + approve
        if busy:
            continue
        snap = lc.snapshot(base_dir, pid)
        trains = [h for h in _replay_headers(ws) if h["split"] == "train" and h["scope"] == "audit"]
        if not trains or trains[-1].get("policy_snapshot") != snap:
            actions.append({"do": "judge_replay_prepare", "project_id": pid, "split": "train", "trials": 1, "policy_snapshot": snap, "why": "no train replay with the current lessons"})
        else:
            actions.append({"do": "dream_prepare", "project_id": pid, "why": "train replay is current; NO_ACTION is the normal answer"})
    order = {"grade": 0, "dream_gate_conclude": 1, "human": 1, "dream_gate_start": 2, "dream_finalize_auto": 3, "judge_replay_prepare": 4, "dream_prepare": 5}
    actions.sort(key=lambda a: order.get(a["do"], 9))  # stable: keeps project order within a kind
    return {"actions": actions, "next": actions[0] if actions else None, "projects": project_ids or projects(base_dir)}
