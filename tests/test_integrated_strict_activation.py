"""Integrated activation -> strict builder -> reviewer -> promotion lifecycle.

The invocation is explicitly simulated client evidence, never real Claude Desktop
telemetry. Bubblewrap itself is real on the Ubuntu verification host.
"""
import json
import subprocess

from outer_loop import git_ops, graph, playbook_activation as activation
from outer_loop.intelligence import dependency_placement as placement
from outer_loop.intelligence.store import FIESStore


def _observations(selected):
    catalog = json.loads(placement.DEFAULT_MANIFEST.read_text())
    by_id = {item["id"]: item for item in catalog["capabilities"]}
    return {"observations": [{
        "capability_id": capability,
        "installation_host": by_id[capability]["installation_host"],
        "execution_host": by_id[capability]["execution_host"],
        "invocation_host": by_id[capability]["invocation_host"],
        "readiness_probe": by_id[capability]["readiness_probe"],
        "status": "pass",
        "evidence": "simulated-probe://" + capability,
        "verified_by": "external-client-attested",
    } for capability in selected]}


def test_activation_strict_reviewer_promotion_with_real_bwrap(tmp_path, monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION", "1")
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.delenv("OUTER_LOOP_SANDBOX_DISABLED", raising=False)
    base = tmp_path
    project_id = "integrated"
    git_ops.init_project(base, project_id)
    backlog = {
        "task_spec_id": "task-1",
        "objective_summary": "Integrated strict activation",
        "confidence": "high",
        "created_at": "2026-11-05T00:00:00+00:00",
        "acceptance_criteria": [{
            "id": "ac-1", "persona_id": "p", "statement": "works",
            "classification": "structural",
        }],
    }
    workspace = base / "workspace" / project_id
    git_ops.write_and_commit_outer_loop_files(
        workspace, {"backlog/task-1.json": git_ops.dump_json(backlog)}, message="seed task"
    )

    proposal = activation.propose(
        base, project_id, "task-1", domain="software_engineering",
        primary_method="bmad", selected_capabilities=["factory-mcp", "bmad"],
        observations=_observations(["factory-mcp", "bmad"]),
        command="/bmad", command_discovery_ref="simulated-client://commands/1",
        rationale="integration verification",
    )
    activation.approve(
        base, project_id, "task-1", proposal_sha256=proposal["proposal_sha256"],
        command="/bmad", approved_by="Test Owner",
    )
    activation.record_invocation(
        base, project_id, "task-1", command="/bmad",
        invocation_ref="simulated-client://invocations/1", client="simulated-mcp-client",
    )

    compiled = graph.build_graph(graph.build_checkpointer(str(base / "checkpoints.db")))
    _, config = graph.start_run(
        compiled, project_id=project_id, run_number=1, base_dir=base,
        task_spec_id="task-1", enable_evaluation_plan=False,
    )
    worktree = base / "worktrees" / project_id / "run-1"
    (worktree / "Makefile").write_text(
        "install:\n\t@true\n"
        "test:\n\t@true\n"
        "run:\n\t@true\n"
        "ready:\n\t@true\n"
        "stop:\n\t@true\n"
    )
    (worktree / "AGENTS.md").write_text("# integration fixture\n")
    subprocess.run(["git", "add", "-A"], cwd=worktree, check=True)
    subprocess.run(
        ["git", "-c", "user.email=test@example.invalid", "-c", "user.name=Test",
         "commit", "-m", "implement fixture"], cwd=worktree, check=True,
        capture_output=True,
    )
    commit = git_ops.get_commit_sha(worktree)

    graph.resume_run(compiled, config, {
        "harness_used": "claude-code",
        "commit_sha": commit,
        "inner_loop_gate_status": "passed",
        "submitted_at": "2026-11-05T00:01:00+00:00",
        "builder_session_id": "builder-A",
        "workflow_receipt": {
            "primary_method": "bmad",
            "selected_capabilities": ["factory-mcp", "bmad"],
            "method_status": "invoked",
            "client_invocation_ref": "simulated-client://invocations/1",
            "preflight_evidence_ref": "simulated-probe://bundle/1",
        },
    })
    assert compiled.get_state(config).next == ("await_external_review",)

    graph.resume_external_review(compiled, config, {
        "artifact_commit_sha": commit,
        "reviewer_actor": "reviewer-B",
        "reviewer_session_id": "reviewer-B",
        "review_evidence_ref": "simulated-review://1",
        "findings": [{
            "acceptance_criterion_id": "ac-1",
            "pass": True,
            "reason": "verified fixture",
            "evidence_ref": "artifact://ac-1",
        }],
    })
    state = compiled.get_state(config).values
    assert state["outcome"] == "promoted"
    assert FIESStore(base).list_events(event_type="playbook_activation.activated")
    assert FIESStore(base).list_events(event_type="outer_loop.external_review_completed")
