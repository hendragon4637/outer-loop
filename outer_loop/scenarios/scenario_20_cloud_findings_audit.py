"""
Scenario 20: the full new north-star-audit cloud-findings flow, end to
end, through the real LangGraph graph -- the one new mechanism no
existing scenario exercises at all (scenario_17 bypasses northstar_
graph.py entirely and writes findings.json directly; this is the first
scenario to drive start_northstar_audit/submit_northstar_plan/submit_
northstar_findings for real).

Covers:
  [1] A plan with one method="run-script" criterion and one
      method="use-cloud-browser" criterion: submit_northstar_plan
      resumes through await_northstar_plan's own write and immediately
      re-pauses at the new await_cloud_findings node (rather than
      falling straight through to evaluate_northstar), with the
      interrupt payload's criteria_needing_cloud_grading containing
      exactly the use-cloud-browser entry.
  [2] status.get_northstar_audit_status() reports
      phase == "awaiting_cloud_findings" while paused there.
  [3] submit_northstar_findings's synchronous validation: a missing
      criterion id, an extra/mistargeted criterion id, and a finding
      missing a required field each raise ValueError -- and the graph
      stays paused at await_cloud_findings afterward (none of those
      bad calls accidentally resumed anything).
  [4] A valid findings submission resumes all the way through
      evaluate_northstar with no further pause: the run-script
      criterion resolves via plan_executor (deterministic, no fake
      evaluator needed), the cloud-browser criterion resolves via the
      submitted external finding, both end up in evaluation_findings
      with pass=True and auto-filled persona_id/commit_sha/
      grading_provider="cloud-session:browser" for the cloud one, and
      the findings are really committed to master's audits/<id>/
      findings.json (read back via git_ops.read_worktree_file).
  [5] The pass-through case: an audit whose compiled plan has no
      use-cloud-browser entries at all never pauses at await_cloud_
      findings -- submit_northstar_plan's own call is the last pause,
      resolving straight to a final result with evaluation_findings
      already populated.

No fake evaluator/promptfoo injection needed anywhere: every criterion
in this scenario resolves via plan_executor (method="run-script") or
the new external-findings path, so remaining_batched is always empty
and _evaluation_runner(config) is never actually called.

Run:  python -m outer_loop.scenarios.scenario_20_cloud_findings_audit
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from .. import git_ops, northstar_graph, status as status_mod


_MAKEFILE = (
    "install:\n\t@true\n"
    "run:\n\t@true\n"
    "test:\n\t@true\n"
    "ready:\n\t@true\n"
    "stop:\n\t@true\n"
)
_AGENTS_MD = "# fake project\nBuilt by scenario_20's fixture, not a real inner-loop run.\n"


def _seed_project(base_dir: Path, project_id: str, north_star: dict) -> Path:
    """init_project + commit a trivial Makefile/AGENTS.md + the given
    north_star.json, all directly to master -- the same shape a real
    project reaches via draft/elicit + a real inner-loop run, just
    skipped straight to since none of that machinery is what this
    scenario is testing."""
    workspace_path = git_ops.init_project(base_dir, project_id, assign_port=False)
    (workspace_path / "Makefile").write_text(_MAKEFILE)
    (workspace_path / "AGENTS.md").write_text(_AGENTS_MD)
    git_ops._run_git(["add", "Makefile", "AGENTS.md"], cwd=workspace_path)
    git_ops._run_git(
        ["-c", "user.email=x@x", "-c", "user.name=x", "commit", "-m", "fake project fixture"],
        cwd=workspace_path,
    )
    git_ops.write_and_commit_outer_loop_files(
        workspace_path,
        {"north_star.json": git_ops.dump_json({"north_star": north_star})},
        message="outer-loop: seed north_star.json",
    )
    return workspace_path


def _north_star(ac_ids: list[str]) -> dict:
    return {
        "purpose": "a fake project for scenario_20",
        "capabilities": [{"id": "C-1", "statement": "does a thing"}],
        "acceptance_criteria": [
            {
                "id": cid,
                "persona_id": "p-1",
                "statement": f"criterion {cid} holds",
                "classification": "structural",
                "target_id": "C-1",
            }
            for cid in ac_ids
        ],
    }


def main() -> int:
    print(f"\n{'=' * 72}\nnorthstar_graph.py: the full cloud-findings audit flow, end to end\n{'=' * 72}")

    tmp = Path(tempfile.mkdtemp(prefix="outer-loop-scenario20-"))
    try:
        base_dir = tmp / "home"
        cp = northstar_graph.build_northstar_checkpointer(str(tmp / "northstar_checkpoints.db"))
        graph = northstar_graph.build_northstar_graph(cp)

        print("[1] start_northstar_audit -> submit a plan with a run-script + a use-cloud-browser "
              "criterion -> re-pauses at await_cloud_findings ...")
        _seed_project(base_dir, "proj-cloud", _north_star(["ac-script", "ac-cloud"]))
        result, config = northstar_graph.start_northstar_audit(graph, project_id="proj-cloud", base_dir=base_dir)
        if not northstar_graph.is_paused(result):
            print(f"    FAIL: expected the audit to pause at await_northstar_plan, got {result}")
            return 1

        plan = {
            "source_commit": result["__interrupt__"][0].value["source_commit"],
            "criteria": [
                {
                    "check_id": "ac-script", "location": "n/a", "method": "run-script",
                    "script": "exit 0", "verification_notes": "trivial always-pass script",
                },
                {
                    "check_id": "ac-cloud", "location": "n/a", "method": "use-cloud-browser",
                    "verification_notes": "graded externally by a cloud session",
                },
            ],
        }
        result = northstar_graph.submit_northstar_plan(graph, config, plan)
        if not northstar_graph.is_paused(result):
            print(f"    FAIL: expected a second pause at await_cloud_findings, got {result}")
            return 1
        interrupt_payload = result["__interrupt__"][0].value
        if interrupt_payload.get("stage") != "await_cloud_findings":
            print(f"    FAIL: expected stage=await_cloud_findings, got {interrupt_payload.get('stage')}")
            return 1
        needing = interrupt_payload.get("criteria_needing_cloud_grading") or []
        needing_ids = {c["id"] for c in needing}
        if needing_ids != {"ac-cloud"}:
            print(f"    FAIL: expected criteria_needing_cloud_grading == {{'ac-cloud'}}, got {needing_ids}")
            return 1
        print("    ok: plan with a use-cloud-browser entry re-pauses at await_cloud_findings, "
              "listing exactly that criterion")

        print("[2] status reports phase == 'awaiting_cloud_findings' while paused there ...")
        audit_status = status_mod.get_northstar_audit_status(graph, config)
        if audit_status["phase"] != "awaiting_cloud_findings":
            print(f"    FAIL: expected phase 'awaiting_cloud_findings', got {audit_status['phase']}")
            return 1
        print("    ok: status reflects the new pause point")

        print("[3] submit_northstar_findings validation rejects bad submissions, leaving the pause untouched ...")
        try:
            northstar_graph.submit_northstar_findings(graph, config, [])
            print("    FAIL: expected ValueError for a missing finding (ac-cloud never submitted)")
            return 1
        except ValueError:
            pass
        try:
            northstar_graph.submit_northstar_findings(
                graph, config,
                [
                    {"acceptance_criterion_id": "ac-cloud", "pass": True, "reason": "looks fine"},
                    {"acceptance_criterion_id": "ac-not-pending", "pass": True, "reason": "shouldn't be here"},
                ],
            )
            print("    FAIL: expected ValueError for an extra/mistargeted criterion id")
            return 1
        except ValueError:
            pass
        try:
            northstar_graph.submit_northstar_findings(
                graph, config, [{"acceptance_criterion_id": "ac-cloud", "pass": True}],
            )
            print("    FAIL: expected ValueError for a finding missing the required 'reason' field")
            return 1
        except ValueError:
            pass
        still_paused_status = status_mod.get_northstar_audit_status(graph, config)
        if still_paused_status["phase"] != "awaiting_cloud_findings":
            print(f"    FAIL: a rejected submission must not have resumed anything, got phase "
                  f"{still_paused_status['phase']}")
            return 1
        print("    ok: missing/extra/incomplete submissions all raise ValueError without disturbing the pause")

        print("[4] a valid findings submission resumes all the way to evaluate_northstar, "
              "with both criteria correctly resolved ...")
        result = northstar_graph.submit_northstar_findings(
            graph, config,
            [{"acceptance_criterion_id": "ac-cloud", "pass": True, "reason": "the live artifact behaves correctly"}],
        )
        if northstar_graph.is_paused(result):
            print(f"    FAIL: expected no further pause after a valid findings submission, got {result}")
            return 1
        findings = result.get("evaluation_findings")
        if not findings or len(findings) != 2:
            print(f"    FAIL: expected exactly 2 evaluation_findings, got {findings}")
            return 1
        findings_by_id = {f["acceptance_criterion_id"]: f for f in findings}
        script_finding = findings_by_id.get("ac-script")
        cloud_finding = findings_by_id.get("ac-cloud")
        if not script_finding or script_finding["pass"] is not True or script_finding["grading_provider"] != "plan-executor:run-script":
            print(f"    FAIL: expected ac-script to pass via plan-executor:run-script, got {script_finding}")
            return 1
        if not cloud_finding or cloud_finding["pass"] is not True:
            print(f"    FAIL: expected ac-cloud to pass, got {cloud_finding}")
            return 1
        if cloud_finding.get("grading_provider") != "cloud-session:browser":
            print(f"    FAIL: expected ac-cloud's grading_provider to be auto-filled 'cloud-session:browser', got {cloud_finding}")
            return 1
        if cloud_finding.get("persona_id") != "p-1":
            print(f"    FAIL: expected ac-cloud's persona_id to be auto-filled from the criterion ('p-1'), got {cloud_finding}")
            return 1
        if not cloud_finding.get("commit_sha"):
            print(f"    FAIL: expected ac-cloud's commit_sha to be auto-filled, got {cloud_finding}")
            return 1
        workspace_path = base_dir / "workspace" / "proj-cloud"
        audit_id = config["metadata"]["audit_id"]
        on_disk = git_ops.read_worktree_file(
            workspace_path, f"{git_ops.OUTER_LOOP_DIR}/audits/{audit_id}/findings.json"
        )
        if on_disk is None or "ac-cloud" not in on_disk or "ac-script" not in on_disk:
            print(f"    FAIL: expected both findings to be committed to master, got {on_disk!r}")
            return 1
        print("    ok: run-script resolves deterministically, use-cloud-browser resolves from the submitted "
              "external finding, both land in findings.json on master")

        print("[5] a plan with NO use-cloud-browser entries never pauses at await_cloud_findings at all ...")
        _seed_project(base_dir, "proj-no-cloud", _north_star(["ac-only-script"]))
        result2, config2 = northstar_graph.start_northstar_audit(graph, project_id="proj-no-cloud", base_dir=base_dir)
        plan2 = {
            "source_commit": result2["__interrupt__"][0].value["source_commit"],
            "criteria": [{
                "check_id": "ac-only-script", "location": "n/a", "method": "run-script",
                "script": "exit 0", "verification_notes": "trivial always-pass script",
            }],
        }
        result2 = northstar_graph.submit_northstar_plan(graph, config2, plan2)
        if northstar_graph.is_paused(result2):
            print(f"    FAIL: expected no pause at all for a plan with no use-cloud-browser entries, got {result2}")
            return 1
        findings2 = result2.get("evaluation_findings")
        if not findings2 or len(findings2) != 1 or findings2[0]["acceptance_criterion_id"] != "ac-only-script":
            print(f"    FAIL: expected exactly ac-only-script's finding, got {findings2}")
            return 1
        print("    ok: await_cloud_findings is a true no-op pass-through when nothing needs cloud grading")

        print("PASS: northstar_graph.py cloud-findings audit flow")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
