"""AQ-002 disposable integration demo: existing Outer Loop lifecycle + quality_graph, real SqliteSaver, scratch FIES, two processes."""
import json, subprocess, sys
from pathlib import Path
from outer_loop import git_ops, graph as G, sandbox
from outer_loop.intelligence.store import FIESStore
from outer_loop.intelligence import artifact_quality as q
from outer_loop.quality_graph import build_quality_graph
from langgraph.types import Command

S = Path("/scratch"); BASE = S / "base"; CP = str(S / "cp.db"); PID = "aq002demo"
V1 = ('<!doctype html><html><head><title>w</title><style>:focus{outline:none}</style></head><body><div><h1>Notes</h1><input id=q><button>Go</button></div></body></html>')
V2 = ('<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width"><title>Notes</title><style>body{font:16px sans-serif}:focus-visible{outline:3px solid #fb0}</style></head><body><main><h1>Notes</h1><label for="q">Query</label><input id="q"><button>Go</button></main></body></html>')
V3 = V2.replace("<main>", "<div>").replace("</main>", "</div>")        # regression: landmark lost
LAY = {"h_overflow": False}
CRIT = ["ac-1", "ac-2"]

def snap(html, scores, tp): return {"html": html, "scores": scores, "tasks_passed": tp, "layout": LAY}

def start_q(g, tid, **extra):
    cfg = {"configurable": {"thread_id": tid}}
    ref = extra.pop("artifact_ref", None) or json.load(open(S / "phaseA.json"))["sha"]
    g.invoke({"project_id": PID, "run_id": f"{PID}/run-1", "artifact_ref": ref, "profile": "interactive_widget", "tasks_sha256": "frozen-tasks-demo", **extra}, cfg)
    return cfg

def step(g, cfg, v): return g.invoke(Command(resume=v), cfg)

def open_graphs():
    cp = G.build_checkpointer(CP)
    return cp, G.build_graph(cp), build_quality_graph(cp, FIESStore(BASE))

def phase_a():
    sandbox.strict_artifact_run = lambda argv, *, cwd, timeout: subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    cp, lg, qg = open_graphs()
    git_ops.init_project(BASE, PID)
    entry = {"task_spec_id": "task-1", "objective_summary": "x", "confidence": "high", "created_at": "2026-01-01T00:00:00+00:00",
             "acceptance_criteria": [{"id": c, "persona_id": "p", "statement": c, "classification": "structural"} for c in CRIT]}
    git_ops.write_and_commit_outer_loop_files(BASE / "workspace" / PID, {"backlog/task-1.json": git_ops.dump_json(entry)}, message="seed")
    _, cfg = G.start_run(lg, project_id=PID, run_number=1, base_dir=BASE, task_spec_id="task-1")
    wt = Path(lg.get_state(cfg).values["worktree_path"])
    (wt / "Makefile").write_text("".join(f"{t}:\n\t@true\n" for t in ("install", "run", "test", "ready", "stop")))
    (wt / "AGENTS.md").write_text("# a\n"); (wt / "index.html").write_text(V1)
    subprocess.run(["git", "add", "-A"], cwd=wt, check=True); subprocess.run(["git", "commit", "-qm", "impl v1"], cwd=wt, check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=wt, text=True).strip()
    sub = {"harness_used": "claude-code", "commit_sha": sha, "inner_loop_gate_status": "passed", "submitted_at": "t", "builder_session_id": "builder-A",
           "workflow_receipt": {"primary_method": "bmad", "selected_capabilities": ["factory-mcp", "bmad"], "method_status": "invoked", "client_invocation_ref": "trace://b", "preflight_evidence_ref": "probe://b"}}
    G.resume_run(lg, cfg, sub)
    rev = {"artifact_commit_sha": sha, "reviewer_actor": "rev-B", "reviewer_session_id": "rev-B", "review_evidence_ref": "trace://r",
           "findings": [{"acceptance_criterion_id": c, "pass": True, "reason": "m", "evidence_ref": f"a://{c}"} for c in CRIT]}
    G.resume_external_review(lg, cfg, rev)       # SYNTHETIC FIXTURE reviewer: not an FR-001 independent review
    outcome = lg.get_state(cfg).values.get("outcome")
    # quality loop on the run's committed artifact, sharing the same checkpoint db and the same FIES store
    qcfg = start_q(qg, f"{PID}/quality-1-1", artifact_ref=sha)
    step(qg, qcfg, snap(V1, {"D1": 1}, 1))
    step(qg, qcfg, {"defects": [{"id": "d1", "evidence": "gates U1/U6/U7 fail"}], "playbook_ref": "none"})
    step(qg, qcfg, snap(V2, {"D1": 3}, 3))
    nxt = qg.get_state(qcfg).next
    json.dump({"lifecycle_outcome": outcome, "sha": sha, "qthread": qcfg["configurable"]["thread_id"], "q_next_before_exit": list(nxt),
               "lifecycle_cfg": cfg["configurable"]["thread_id"]}, open(S / "phaseA.json", "w"))
    print("PHASE A done; lifecycle outcome =", outcome, "; quality graph paused at", nxt)

def phase_b():
    a = json.load(open(S / "phaseA.json"))
    cp, lg, qg = open_graphs()                    # NEW PROCESS, same sqlite file
    store = FIESStore(BASE)
    calls = []
    real_run, real_popen = subprocess.run, subprocess.Popen
    def boom(*x, **k): calls.append(1); raise AssertionError("quality graph must not execute anything")
    qcfg = {"configurable": {"thread_id": a["qthread"]}}
    out = {"resumed_next": list(qg.get_state(qcfg).next)}
    subprocess.run = subprocess.Popen = boom
    try:
        r = step(qg, qcfg, {"order_xy": "first", "order_yx": "second", "labels": {"X": "candidate", "Y": "baseline"}})
        out["s1_pass"] = r["decision"]["action"]; out["s1_reason"] = r["decision"]["reason"]
        # s2 regression: candidate loses landmark -> reject (never best)
        c2 = start_q(qg, f"{PID}/quality-1-2"); step(qg, c2, snap(V2, {"D1": 3}, 3)); step(qg, c2, {"defects": [{"id": "d"}]}); step(qg, c2, snap(V3, {"D1": 3}, 3))
        r2 = step(qg, c2, {"order_xy": "first", "order_yx": "second", "labels": {"X": "candidate", "Y": "baseline"}})
        out["s2"] = (r2["decision"]["action"], r2["decision"]["reason"])
        # s3 ties: revise until cap, then escalate
        c3 = start_q(qg, f"{PID}/quality-1-3", max_iterations=3); step(qg, c3, snap(V1, {"D1": 1}, 1)); acts = []
        for i in range(5):
            step(qg, c3, {"defects": [{"id": "d"}]}); step(qg, c3, snap(V1 + f"<!--{i}-->", {"D1": 1}, 1))
            r3 = step(qg, c3, {"order_xy": "first", "order_yx": "first", "labels": {"X": "candidate", "Y": "baseline"}})
            acts.append(r3["decision"]["action"])
            if acts[-1] != "revise": break
        out["s3_actions"] = acts; out["s3_reason"] = r3["decision"]["reason"]
        # s5: strictly improving candidates whose blinded pair ties -> revise until the iteration cap, then stop
        c5 = start_q(qg, f"{PID}/quality-1-5", max_iterations=3); step(qg, c5, snap(V1, {"D1": 1}, 1)); acts5 = []
        for i in range(5):
            step(qg, c5, {"defects": [{"id": "d"}]}); step(qg, c5, snap(V1 + f"<!--c{i}-->", {"D1": 2 + i}, 1 + i))
            r5 = step(qg, c5, {"order_xy": "first", "order_yx": "first", "labels": {"X": "candidate", "Y": "baseline"}})
            acts5.append(r5["decision"]["action"])
            if acts5[-1] != "revise": break
        out["s5_actions"] = acts5; out["s5_reason"] = r5["decision"]["reason"]
        # s4 missing critique -> escalate
        c4 = start_q(qg, f"{PID}/quality-1-4"); step(qg, c4, snap(V1, {}, 0)); r4 = step(qg, c4, {"defects": []}); out["s4"] = r4["decision"]["action"]
    finally:
        subprocess.run, subprocess.Popen = real_run, real_popen
    out["subprocess_calls_during_quality_graph"] = len(calls)
    out["lifecycle_state_after_restart"] = lg.get_state({"configurable": {"thread_id": a["lifecycle_cfg"]}}).values.get("outcome")
    con = store._connect()
    out["fies_events"] = [dict(zip(("type", "project", "run", "artifact"), x)) for x in con.execute("select event_type, project_id, run_id, artifact_id from events order by rowid")]
    out["checkpoint_threads"] = sorted(x[0] for x in __import__("sqlite3").connect(CP).execute("select distinct thread_id from checkpoints"))
    out["lifecycle_outcome_phaseA"] = a["lifecycle_outcome"]
    json.dump(out, open(S / "result.json", "w"), indent=1); print(json.dumps(out, indent=1))

{"a": phase_a, "b": phase_b}[sys.argv[1]]()
