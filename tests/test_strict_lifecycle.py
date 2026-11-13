"""Disposable end-to-end strict lifecycle: approved-client builder receipt -> external review -> promote/escalate -> FIES."""
import json, os, subprocess, tempfile
from pathlib import Path
import pytest

from outer_loop import git_ops, graph as G, sandbox
from outer_loop.intelligence.store import FIESStore

CRIT = ["ac-1", "ac-2"]


@pytest.fixture()
def env(monkeypatch, tmp_path):
    for k in ("OUTER_LOOP_GITEA_URL", "OUTER_LOOP_GITEA_TOKEN", "OUTER_LOOP_GITHUB_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    # This is an isolated FUNCTIONAL graph fixture, not a sandbox escape
    # test. Real strict sandbox must be tested on Ubuntu with bwrap.
    monkeypatch.setattr(sandbox, "strict_artifact_run",
                        lambda argv, *, cwd, timeout: subprocess.run(
                            argv, cwd=cwd, capture_output=True, text=True, timeout=timeout))
    g = G.build_graph(G.build_checkpointer(str(tmp_path / "cp.db")))
    return g, tmp_path


def _seed(base, pid):
    git_ops.init_project(base, pid)
    entry = {"task_spec_id": "task-1", "objective_summary": "x", "confidence": "high", "created_at": "2026-01-01T00:00:00+00:00",
             "acceptance_criteria": [{"id": c, "persona_id": "p", "statement": c, "classification": "structural"} for c in CRIT]}
    git_ops.write_and_commit_outer_loop_files(base / "workspace" / pid, {"backlog/task-1.json": git_ops.dump_json(entry)}, message="seed")


def _build(wt):
    wt = Path(wt)
    (wt / "Makefile").write_text("".join(f"{t}:\n\t@true\n" for t in ("install", "run", "test", "ready", "stop")))
    (wt / "AGENTS.md").write_text("# a\n")
    subprocess.run(["git", "add", "-A"], cwd=wt, check=True)
    subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=c", "commit", "-qm", "impl"], cwd=wt, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=wt, text=True).strip()


def _sub(sha):
    return {"harness_used": "claude-code", "commit_sha": sha, "inner_loop_gate_status": "passed", "submitted_at": "t",
            "builder_session_id": "builder-A",
            "workflow_receipt": {"primary_method": "bmad", "selected_capabilities": ["factory-mcp", "bmad"], "method_status": "invoked",
                                 "client_invocation_ref": "trace://b", "preflight_evidence_ref": "probe://b"}}


def _rev(sha, passes, **o):
    r = {"artifact_commit_sha": sha, "reviewer_actor": "rev-B", "reviewer_session_id": "rev-B", "review_evidence_ref": "trace://r",
         "findings": [{"acceptance_criterion_id": c, "pass": p, "reason": "m", "evidence_ref": f"a://{c}"} for c, p in zip(CRIT, passes)]}
    r.update(o)
    return r


def _run(env, pid, passes):
    g, base = env
    _seed(base, pid)
    _, cfg = G.start_run(g, project_id=pid, run_number=1, base_dir=base, task_spec_id="task-1")
    wt = g.get_state(cfg).values["worktree_path"]
    sha = _build(wt)
    with pytest.raises(ValueError, match="strict builder submission rejected"):
        G.resume_run(g, cfg, {"harness_used": "claude-code", "commit_sha": sha, "inner_loop_gate_status": "passed", "submitted_at": "t"})
    G.resume_run(g, cfg, _sub(sha))
    assert g.get_state(cfg).next == ("await_external_review",)
    with pytest.raises(ValueError, match="external review rejected"):
        G.resume_external_review(g, cfg, _rev(sha, passes, reviewer_session_id="builder-A", reviewer_actor="builder-A"))
    G.resume_external_review(g, cfg, _rev(sha, passes))
    return g, cfg, base, sha


def test_passing_review_promotes_and_records_fies(env):
    g, cfg, base, sha = _run(env, "okp", [True, True])
    st = g.get_state(cfg).values
    assert st["outcome"] == "promoted"
    assert subprocess.run(["git", "merge-base", "--is-ancestor", sha, "master"], cwd=base / "workspace" / "okp").returncode == 0
    ev = FIESStore(base).list_events(event_type="outer_loop.external_review_completed")
    assert ev and ev[0]["artifact_id"] == sha


def test_passing_run_records_learning_receipt_in_observe_mode(env, monkeypatch):
    from outer_loop import learning_evidence

    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")
    g, cfg, base, _ = _run(env, "learning-run", [True, True])
    state = g.get_state(cfg).values
    assert state["outcome"] == "promoted"
    rows = learning_evidence.query_candidates(base)["items"]
    assert len(rows) == 1
    assert rows[0]["source_kind"] == "run"
    assert rows[0]["source_id"] == "learning-run/run-1"
    assert rows[0]["status"] == "not_eligible"


def test_strict_lifecycle_observe_mode_releases_lock_and_records_receipt(env, monkeypatch):
    from outer_loop import learning_evidence, rails

    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")
    g, cfg, base, sha = _run(env, "lockp", [True, True])
    assert g.get_state(cfg).values["outcome"] == "promoted"
    assert rails.get_lock(base, "lockp") is None  # run lock released despite learning capture
    rows = learning_evidence.query_candidates(base)["items"]
    assert [r["source_id"] for r in rows] == ["lockp/run-1"]


def test_failing_review_escalates_with_reason_and_no_ubuntu_llm(env, monkeypatch):
    import subprocess as sp
    spawned = []
    real = sp.Popen
    monkeypatch.setattr(sp, "Popen", lambda argv, *a, **k: spawned.append(argv) or real(argv, *a, **k))
    g, cfg, base, sha = _run(env, "badp", [True, False])
    st = g.get_state(cfg).values
    assert st["outcome"] == "escalated"
    assert st["escalation"]["trigger_reason"] == "strict_external_review_failed"
    assert st["escalation"]["context"]["failed_criteria"] == ["ac-2"]
    assert not any("opencode" in " ".join(map(str, a)) or "promptfoo" in " ".join(map(str, a)) for a in spawned)
    assert subprocess.run(["git", "merge-base", "--is-ancestor", sha, "master"], cwd=base / "workspace" / "badp").returncode != 0


# ---- project-level North Star audit through the existing external path ----
def _ns_project(base, pid):
    _seed(base, pid)
    ns = {"purpose": "p", "stakeholders": [{"id": "p", "name": "n", "role": "r", "disposition": "d"}],
          "acceptance_criteria": [{"id": c, "persona_id": "p", "statement": c, "classification": "structural", "target_id": "cap-1"} for c in CRIT]}
    ws = base / "workspace" / pid
    _build(ws)  # promoted-artifact stand-in: Makefile contract + AGENTS.md on master
    git_ops.write_and_commit_outer_loop_files(base / "workspace" / pid, {"north_star.json": git_ops.dump_json({"north_star": ns})}, message="ns")


def _ns_graph(tmp_path):
    from outer_loop import northstar_graph as N
    return N, N.build_northstar_graph(N.build_northstar_checkpointer(str(tmp_path / "ns.db")))


def _plan(src, methods):
    return {"source_commit": src, "criteria": [{"check_id": c, "location": "x", "method": m, "verification_notes": "n"} for c, m in zip(CRIT, methods)]}


def test_northstar_strict_all_cloud_pauses_and_accepts_external_findings(env):
    g, base = env
    N, ng = _ns_graph(base)
    _ns_project(base, "ns1")
    res, cfg = N.start_northstar_audit(ng, project_id="ns1", base_dir=base)
    assert (N.pending_interrupt(res) or {}).get("stage") == "await_northstar_plan"
    N.submit_northstar_plan(ng, cfg, _plan(ng.get_state(cfg).values["source_commit"], ["use-cloud-browser"] * 2))
    assert ng.get_state(cfg).next == ("await_cloud_findings",)
    with pytest.raises(ValueError):
        N.submit_northstar_findings(ng, cfg, [{"acceptance_criterion_id": "ac-1", "pass": True, "reason": "r"}])
    with pytest.raises(ValueError, match="strict finding"):   # anonymous / unevidenced verdicts refused
        N.submit_northstar_findings(ng, cfg, [{"acceptance_criterion_id": c, "pass": True, "reason": "r"} for c in CRIT])
    N.submit_northstar_findings(ng, cfg, [{"acceptance_criterion_id": c, "pass": True, "reason": "r", "evidence_ref": f"a://{c}", "session_id": "rev-B"} for c in CRIT])
    assert FIESStore(base).list_events(event_type="outer_loop.northstar_external_review_completed")
    out = ng.get_state(cfg).values.get("evaluation_findings")
    assert out and all(f["pass"] for f in out)


def test_northstar_strict_noncloud_plan_never_runs_promptfoo_or_scripts(env, monkeypatch):
    g, base = env
    N, ng = _ns_graph(base)
    _ns_project(base, "ns2")
    import subprocess as sp
    spawned = []
    real = sp.Popen
    monkeypatch.setattr(sp, "Popen", lambda argv, *a, **k: spawned.append(argv) or real(argv, *a, **k))
    res, cfg = N.start_northstar_audit(ng, project_id="ns2", base_dir=base)
    N.submit_northstar_plan(ng, cfg, _plan(ng.get_state(cfg).values["source_commit"], ["run-script", "read-code"]))
    st = ng.get_state(cfg).values
    assert not st.get("evaluation_findings")      # must NOT look like a pass
    assert not any("promptfoo" in " ".join(map(str, a)) for a in spawned)
