"""Bounded artifact-quality loop as a small LangGraph graph (AQ-001, Lane E).

Follows the northstar_graph / backlog_graph pattern: its own StateGraph, interrupt()/Command(resume=...) for each step that
needs an evaluator or a Builder, and a SqliteSaver checkpointer from graph.build_checkpointer. It is NOT a new orchestrator:
it runs no agent, shell or browser. The caller supplies each interrupt's resume value; this graph freezes inputs, runs the
deterministic checks, applies the decision rules and records FIES events. Evaluator input is provisional and internal;
FR-001 independent review stays external. The FIES event is the durable checkpoint; the LangGraph checkpointer only makes
the loop resumable.
"""
from __future__ import annotations

import hashlib
import json
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .intelligence import artifact_quality as q


class QualityState(TypedDict, total=False):
    project_id: str
    run_id: str          # use the lifecycle thread id (<project>/run-<n>) so FIES events join with outer_loop.* events
    artifact_ref: str    # lifecycle artifact identity (git commit sha of the run); recorded as the FIES artifact_id
    profile: str
    headline_phrases: list
    playbook_ref: str
    tasks_sha256: str
    max_iterations: int
    history: list
    iteration: int
    critique: dict
    comparison: dict
    decision: dict


def _snap(html: str, st: QualityState, scores: dict, tasks_passed: int, layout):
    rep = q.inspect_html(html)
    gates = {g["id"]: g["status"] for g in q.evaluate_profile(rep, st["profile"], headline_phrases=st.get("headline_phrases"), layout=layout)}
    return {"artifact_sha256": rep["artifact_sha256"], "scores": scores, "gates": gates, "tasks_passed": tasks_passed}


def build_quality_graph(checkpointer, store=None):
    def freeze(s: QualityState) -> dict:
        return {"iteration": 0, "history": [], "decision": {}, "max_iterations": min(int(s.get("max_iterations", q.MAX_ITERATIONS)), q.MAX_ITERATIONS),
                "playbook_ref": s.get("playbook_ref", "none")}

    def await_baseline(s: QualityState) -> dict:
        sub = interrupt({"stage": "await_baseline", "need": "baseline html, scores, tasks_passed, layout probe"})
        return {"history": [{"iteration": 0, **_snap(sub["html"], s, sub.get("scores", {}), sub.get("tasks_passed", 0), sub.get("layout"))}]}

    def await_critique(s: QualityState) -> dict:
        crit = interrupt({"stage": "await_critique", "artifact_sha256": s["history"][-1]["artifact_sha256"],
                          "need": "evidence-backed critique with prioritized defects and a playbook ref"})
        if not isinstance(crit, dict) or not crit.get("defects"):
            return {"decision": {"action": "escalate", "reason": "critique missing or without defects"}}
        return {"critique": crit, "playbook_ref": crit.get("playbook_ref", s.get("playbook_ref", "none")), "decision": {}}

    def await_candidate(s: QualityState) -> dict:
        sub = interrupt({"stage": "await_candidate", "iteration": s["iteration"] + 1,
                         "need": "revised candidate html from an isolated Builder (no protected criteria, no holdouts)"})
        snap = {"iteration": s["iteration"] + 1, **_snap(sub["html"], s, sub.get("scores", {}), sub.get("tasks_passed", 0), sub.get("layout"))}
        return {"history": s["history"] + [snap], "iteration": s["iteration"] + 1}

    def await_comparison(s: QualityState) -> dict:
        cmp_ = interrupt({"stage": "await_comparison", "baseline_sha256": s["history"][0]["artifact_sha256"],
                          "candidate_sha256": s["history"][-1]["artifact_sha256"],
                          "need": "blinded pair in both orders: {order_xy, order_yx, labels}"})
        return {"comparison": cmp_}

    def decide(s: QualityState) -> dict:
        if s.get("decision", {}).get("action") == "escalate":
            return {}
        rule = q.refinement_decision(s["history"], max_iterations=s["max_iterations"])
        try:
            pair = q.decide_pair(s["comparison"]["order_xy"], s["comparison"]["order_yx"], s["comparison"]["labels"])
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            return {"decision": {"action": "escalate", "reason": f"malformed comparison: {type(e).__name__}", "rule": rule, "pair": None,
                                 "iteration": s["iteration"], "independent_review": "not done; FR-001 stays external"}}
        if rule["action"] == "revert_and_retry":
            action, reason = "reject", f"regression: {rule.get('rejected')}"
        elif rule["action"] == "stop" and rule["reason"] == "max_iterations" and rule.get("final_is_best") and pair == "candidate":
            action, reason = "pass_provisional", "cap reached on the final iteration; final candidate is best and won the blinded pair in both orders (internal, not independent)"
        elif rule["action"] == "stop":
            action, reason = "escalate", f"stop: {rule['reason']}"
        elif pair == "candidate" and rule["best_index"] == len(s["history"]) - 1:
            action, reason = "pass_provisional", "no regression, improved, blinded pair won in both orders (internal, not independent)"
        elif pair == "baseline":
            action, reason = "reject", "blinded pair preferred the baseline"
        else:
            action, reason = "revise", "tie or not improved; iterations remain"
        return {"decision": {"action": action, "reason": reason, "rule": rule, "pair": pair, "iteration": s["iteration"],
                             "independent_review": "not done; FR-001 stays external"}}

    def persist(s: QualityState) -> dict:
        if store is not None:
            hist = [{k: h[k] for k in ("iteration", "artifact_sha256", "gates", "tasks_passed")} for h in s["history"]]
            key = hashlib.sha256(json.dumps([s.get("run_id"), s.get("artifact_ref"), s["decision"].get("action"), s["decision"].get("iteration"), hist],
                                            sort_keys=True, default=str).encode()).hexdigest()
            if any(e["payload"].get("idempotency_key") == key for e in store.list_events(event_type="artifact_quality.refinement_decision", limit=1000)):
                return {}  # replay/retry after a crash: identical decision already recorded
            q.record(store, "artifact_quality.refinement_decision",
                     {"idempotency_key": key, "decision": s["decision"], "playbook_ref": s.get("playbook_ref", "none"), "tasks_sha256": s.get("tasks_sha256"), "artifact_ref": s.get("artifact_ref"),
                      "history": [{k: h[k] for k in ("iteration", "artifact_sha256", "gates", "tasks_passed")} for h in s["history"]]},
                     project_id=s.get("project_id"), run_id=s.get("run_id"), artifact_id=s.get("artifact_ref") or s["history"][-1]["artifact_sha256"][:16])
        return {}

    g = StateGraph(QualityState)
    for name, fn in (("freeze", freeze), ("await_baseline", await_baseline), ("await_critique", await_critique),
                     ("await_candidate", await_candidate), ("await_comparison", await_comparison), ("decide", decide), ("persist", persist)):
        g.add_node(name, fn)
    g.add_edge(START, "freeze")
    g.add_edge("freeze", "await_baseline")
    g.add_edge("await_baseline", "await_critique")
    g.add_conditional_edges("await_critique", lambda s: "decide" if s.get("decision", {}).get("action") == "escalate" else "await_candidate",
                            {"decide": "decide", "await_candidate": "await_candidate"})
    g.add_edge("await_candidate", "await_comparison")
    g.add_edge("await_comparison", "decide")
    g.add_conditional_edges("decide", lambda s: "await_critique" if s["decision"]["action"] == "revise" else "persist",
                            {"await_critique": "await_critique", "persist": "persist"})
    g.add_edge("persist", END)
    return g.compile(checkpointer=checkpointer)
