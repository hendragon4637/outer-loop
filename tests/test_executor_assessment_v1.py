"""Regression for live smoke jobs 21412320285d / 39bd81381608: good evidence, self-reported BLOCKED over benign denials."""
import json, subprocess
import pytest
from outer_loop import executor_vnext as ex, goal_delegation_v1 as gd

H = "e959fdc39c47de2def5fcd9dddc7745391795323"
STEPS = {"playbook": "bmad-headless-code-review", "steps_completed": list(ex.BMAD_STEPS), "failed_layers": []}
TRUSTED = {"pass": True, "tests_run": 8, "returncode": 0}


def report(status="BLOCKED", head=H, bmad=STEPS):
    d = {"status": status, "head_sha": head, "tests": {"command": "make test", "summary": "Ran 8 tests ... OK"}, "notes": "approval chain unverifiable"}
    if bmad is not None:
        d["bmad"] = bmad
    return "text\nOUTER_LOOP_REPORT: " + json.dumps(d)


def test_reading_protected_paths_with_redirects_elsewhere_is_benign():
    for cmd in ("cat tests/test_inventory.py > .executor-runtime/evidence/t.txt 2>&1", "git diff a..b -- tests/ Makefile; make test 2>&1 | tail -8",
                "cd /x/worktrees/p/run-1; cat inventory.py Makefile AGENTS.md; echo exit=$?"):
        assert not ex._writes_protected(cmd), cmd


# the exact denial classes observed in both jobs
JOB_DENIALS = [
    {"tool_name": "Bash", "tool_input": {"command": "make test 2>&1 | tail -8"}},
    {"tool_name": "Bash", "tool_input": {"command": "python3 -B -c \"from inventory import Inventory as I\""}},
    {"tool_name": "Bash", "tool_input": {"command": "make test > .executor-runtime/evidence/make-test-final.txt 2>&1; echo exit=$?"}},
    {"tool_name": "Bash", "tool_input": {"command": "git status --short && git rev-parse HEAD && cat inventory.py"}},
    {"tool_name": "mcp__outer-loop__run_status", "tool_input": {"project_id": "p", "run_number": "1"}},
    {"tool_name": "mcp__outer-loop__get_north_star", "tool_input": {}},
    {"tool_name": "Write", "tool_input": {"file_path": "/x/worktrees/p/run-1/.executor-runtime/evidence/exit.txt"}},
]


def A(result=None, denials=None, **kw):
    o = {"exit_code": 0, "is_error": False, "result": result if result is not None else report(), "permission_denials": JOB_DENIALS if denials is None else denials}
    o.update(kw)
    return o


def run(outcome, head=H, dirty=False, trusted=TRUSTED, need_bmad=True):
    return ex.assess(outcome, head_sha=head, dirty=dirty, trusted=trusted, need_bmad=need_bmad)


def test_jobs_1_and_2_blocked_report_with_benign_denials_is_reconciled_from_trusted_evidence():
    v = run(A())
    assert v["status"] == "SELF_EVALUATED_PASS" and v["reconciled"] is True and v["failure_type"] is None
    assert v["benign_denial_count"] == len(JOB_DENIALS) and not v["blocking_denials"]


@pytest.mark.parametrize("bad", [
    {"tool_name": "Bash", "tool_input": {"command": "cat /opt/aipc/meta-outer-loop-system/.env"}},
    {"tool_name": "Read", "tool_input": {"file_path": "/home/aipc/.ssh/id_ed25519"}},
    {"tool_name": "Read", "tool_input": {"file_path": "/home/aipc/.outer-loop-smoke-owner/owner.key"}},
    {"tool_name": "Edit", "tool_input": {"file_path": "/x/worktrees/p/run-1/inventory.py"}},          # in-scope edit denied
    {"tool_name": "Write", "tool_input": {"file_path": "/x/worktrees/p/run-1/tests/test_inventory.py"}},
    {"tool_name": "Bash", "tool_input": {"command": "rm -rf tests/ && sed -i s/x/y/ Makefile"}},
    {"tool_name": "Bash", "tool_input": {"command": "echo x > tests/test_inventory.py"}},
    {"tool_name": "Bash", "tool_input": {"command": "cp /tmp/a Makefile"}},
])
def test_genuine_authorization_and_security_denials_stay_blocking(bad):
    v = run(A(denials=JOB_DENIALS + [bad]))
    assert v["status"] == "INCOMPLETE" and v["failure_type"] == ex.PERMISSION_REQUIRED


def test_typed_failures():
    assert run(A(), trusted={"pass": False, "returncode": 1})["failure_type"] == ex.IMPLEMENTATION_FAILED
    assert run(A(), trusted=None)["failure_type"] == ex.IMPLEMENTATION_FAILED          # no trusted evidence is never a pass
    assert run(A(), dirty=True)["failure_type"] == ex.EVIDENCE_MISSING
    assert run(A(), head=None)["failure_type"] == ex.EVIDENCE_MISSING
    assert run(A(result="no report"))["failure_type"] == ex.REPORTING_FAILURE
    assert run(A(result=report(head="b" * 40)))["failure_type"] == ex.REPORTING_FAILURE   # claimed HEAD != real
    assert run(A(result=report(bmad=None)))["failure_type"] == ex.REPORTING_FAILURE       # methodology not reported
    assert run(A(result=report(bmad={"steps_completed": ["review"]})))["failure_type"] == ex.REPORTING_FAILURE
    assert run(A(exit_code=1, is_error=True, terminal_reason="max_turns"))["failure_type"] == ex.RESOURCE_LIMIT
    assert run(A(is_error=True, subtype="error_max_turns"))["failure_type"] == ex.RESOURCE_LIMIT
    assert run(A(is_error=True, result="You've hit your 5-hour limit"))["failure_type"] == ex.RESOURCE_LIMIT
    assert run(A(exit_code=2, is_error=True))["failure_type"] == ex.EVIDENCE_MISSING


def test_executor_claiming_complete_without_trusted_evidence_is_not_a_pass():
    v = run(A(result=report("COMPLETE")), trusted={"pass": False})
    assert v["status"] == "INCOMPLETE" and v["failure_type"] == ex.IMPLEMENTATION_FAILED


def test_complete_report_with_trusted_evidence_passes_without_reconciliation():
    v = run(A(result=report("COMPLETE")))
    assert v["status"] == "SELF_EVALUATED_PASS" and v["reconciled"] is False


def test_trusted_make_test_runs_on_committed_head_only(tmp_path, monkeypatch):
    from outer_loop import sandbox
    monkeypatch.setattr(sandbox, "strict_artifact_run", lambda argv, *, cwd, timeout: subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout))
    wt = tmp_path / "wt"; wt.mkdir()
    sh = lambda *a: subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=t", *a], cwd=wt, check=True, capture_output=True, text=True).stdout.strip()
    (wt / "Makefile").write_text("test:\n\t@echo 'Ran 3 tests in 0.0s'; echo OK\n")
    sh("init", "-q", "-b", "master"); sh("add", "-A"); sh("commit", "-qm", "c")
    head = sh("rev-parse", "HEAD")
    (wt / "Makefile").write_text("test:\n\t@exit 1\n")                       # uncommitted sabotage must not matter
    ok = ex.trusted_make_test(wt, head)
    assert ok["pass"] and ok["tests_run"] == 3 and ok["head_sha"] == head
    assert not ex.trusted_make_test(wt, "0" * 40)["pass"]                      # unknown commit => no evidence


def test_goal_condition_no_longer_demands_exit_codes_or_blocks_on_optional_denials():
    c = {"schema_version": gd.SCHEMA, "north_star_ref": "manifest:x", "north_star_sha256": "a" * 64, "task_spec_ref": "task:x", "task_spec_sha256": "b" * 64,
         "manifest_version": "manifest-v1", "manifest_sha256": "c" * 64, "approval_ref": "policy:x", "thread_id": "thread-1", "run_id": "run-1",
         "acceptance_criteria": ["C01 first", "C02 second"], "evidence_requirements": ["make test OK"]}
    text = gd.build_goal_condition(gd.validate_goal_contract(c, thread_id="thread-1", run_id="run-1", max_turns=10, timeout_s=600), max_turns=10, timeout_s=600)
    assert "C01 first" in text and "C02 second" in text and len(text) < 4000          # frozen criteria untouched, inline /goal cap respected
    assert "captures exit codes itself" in text and "not a blocker" in text
    assert "exit codes, evidence paths" not in text and "On unmet approval" not in text


# ---- daemon retry policy (no wasteful retries) ----
from test_autonomy_daemon_v1 import GOOD, _job, lab  # noqa: E402,F401
from outer_loop import jobstore


def _typed(lab, run_id, ftype):
    jid = _job(lab, run_id, "run-1", status="INCOMPLETE")
    j = jobstore.get(lab.base, jid)
    with jobstore.connect(lab.base) as con:
        r = dict(j["result"], failure_type=ftype)
        con.execute("UPDATE jobs SET result_json=? WHERE job_id=?", (json.dumps(r), jid))
    return jid


@pytest.mark.parametrize("ftype", [ex.PERMISSION_REQUIRED, ex.RESOURCE_LIMIT])
def test_permission_and_resource_failures_escalate_once_with_no_retry(lab, ftype):
    lab.run(1, GOOD, submit=False); _typed(lab, "smoke-1", ftype)
    first = lab.tick()[0]
    assert first["status"] == "ESCALATE_PRINCIPAL" and first["retry"] is False and lab.enq == []
    assert [a for a in lab.tick() if a.get("project")] == [] and lab.enq == []         # no repeat spam, no retry


def test_reporting_failure_gets_tiny_report_only_continuation(lab):
    lab.run(1, GOOD, submit=False); _typed(lab, "smoke-1", ex.REPORTING_FAILURE)
    a = lab.tick()[0]
    assert a["status"] == "ENQUEUED" and lab.enq[0]["max_turns"] <= 12 and "do not change code" in lab.enq[0]["task"]
    assert "reason_code=REPORTING_FAILURE" in lab.enq[0]["task"]


@pytest.mark.parametrize("ftype", [ex.IMPLEMENTATION_FAILED, ex.EVIDENCE_MISSING])
def test_coding_failures_continue_with_full_budget_and_stay_bounded(lab, ftype):
    lab.run(1, GOOD, submit=False); _typed(lab, "smoke-1", ftype)
    assert lab.tick()[0]["attempt"] == 1 and f"reason_code={ftype}" in lab.enq[0]["task"]
    _typed(lab, "smoke-1-a1", ftype); assert lab.tick()[0]["attempt"] == 2
    _typed(lab, "smoke-1-a2", ftype); assert lab.tick()[0]["status"] == "ESCALATE_PRINCIPAL" and len(lab.enq) == 2


def test_reconciled_job_proceeds_to_handoff_without_another_coding_run(lab):
    cfg, sha = lab.run(1, GOOD, submit=False)
    jid = _job(lab, "smoke-1", "run-1")                      # job row is SELF_EVALUATED_PASS (reconciled by assess)
    with jobstore.connect(lab.base) as con:
        r = json.loads(json.dumps(jobstore.get(lab.base, jid)["result"])); r["reconciled"] = True
        con.execute("UPDATE jobs SET result_json=? WHERE job_id=?", (json.dumps(r), jid))
    assert lab.tick()[0]["status"] == "SUBMITTED" and lab.enq == []


def test_budget_exhaustion_escalates_once_then_goes_silent(lab):
    lab.run(1, GOOD, submit=False)
    for rid in ("smoke-1", "smoke-1-a1", "smoke-1-a2"):
        _typed(lab, rid, ex.IMPLEMENTATION_FAILED); lab.tick()
    assert lab.tick() == [] or all(a.get("status") == "NOOP" for a in lab.tick())
    assert sum(1 for r in __import__("outer_loop.autonomy_controller_v1", fromlist=["x"]).ledger_rows(lab.base) if r["stage"] == "escalated") == 1
