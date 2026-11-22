"""Offline negative-path tests; not proof of a live systemd service."""
from pathlib import Path
from outer_loop import autonomous_preflight_v1 as pf


def _enabled(monkeypatch):
    for key, value in {
        "OUTER_LOOP_RUNTIME_GUARDS": "strict",
        "OUTER_LOOP_SANDBOX_DISABLED": "0",
        "OUTER_LOOP_ENABLE_EXECUTOR_VNEXT": "1",
        "OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1": "1",
    }.items():
        monkeypatch.setenv(key, value)


def test_missing_real_path_commands_blocks(monkeypatch, tmp_path):
    _enabled(monkeypatch)
    monkeypatch.setattr(pf.shutil, "which", lambda name: None if name == "repomix" else "/usr/bin/" + name)
    monkeypatch.setattr(pf, "_goal_version", lambda binary: (2, 1, 325))
    swaps = tmp_path / "swaps"
    swaps.write_text("Filename Type Size Used Priority\n")
    report = pf.inspect(proc_swaps=swaps)
    assert report["status"] == "BLOCKED"
    assert "MISSING_EXECUTABLE:repomix" in report["errors"]
    assert report["role_authentication_verified"] is False


def test_exact_strict_sandbox_and_goal_requirements(monkeypatch, tmp_path):
    _enabled(monkeypatch)
    monkeypatch.setattr(pf.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(pf, "_goal_version", lambda binary: (2, 1, 139))
    swaps = tmp_path / "swaps"
    swaps.write_text("Filename Type Size Used Priority\n")
    assert pf.inspect(proc_swaps=swaps)["status"] == "PASS"
    monkeypatch.setenv("OUTER_LOOP_SANDBOX_DISABLED", "1")
    assert "SANDBOX_DISABLED" in pf.inspect(proc_swaps=swaps)["errors"]


def test_swap_and_cli_evidence_missing_fails_closed(monkeypatch, tmp_path):
    _enabled(monkeypatch)
    monkeypatch.setattr(pf.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(pf, "_goal_version", lambda binary: None)
    swaps = tmp_path / "swaps"
    report = pf.inspect(proc_swaps=swaps)
    assert "SWAP_NOT_PROVEN_ZERO" in report["errors"]
    assert "CLAUDE_GOAL_CLI_UNVERIFIED" in report["errors"]


def test_observe_mode_does_not_count_as_strict(monkeypatch, tmp_path):
    _enabled(monkeypatch)
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    monkeypatch.setattr(pf.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(pf, "_goal_version", lambda binary: (2, 2, 0))
    swaps = tmp_path / "swaps"
    swaps.write_text("Filename Type Size Used Priority\n")
    assert "STRICT_RUNTIME_NOT_ENABLED" in pf.inspect(proc_swaps=swaps)["errors"]

def test_goal_cli_version_parser_reads_actual_semver(monkeypatch):
    class Completed:
        returncode = 0
        stdout = "2.1.325 (Claude Code)"
        stderr = ""
    monkeypatch.setattr(pf.subprocess, "run", lambda *args, **kwargs: Completed())
    assert pf._goal_version("/usr/local/bin/claude") == (2, 1, 325)


def test_executor_allowed_tools_accepts_only_fixed_bash_prefixes(monkeypatch):
    import pytest
    from outer_loop import executor_vnext as ev
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_ALLOWED_TOOLS", raising=False)
    assert ev.allowed_tools() == []
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_ALLOWED_TOOLS", "Bash(make test),Bash(git add:*),Bash(git commit:*)")
    assert ev.allowed_tools() == ["Bash(make test)", "Bash(git add:*)", "Bash(git commit:*)"]
    for bad in ("Bash", "Bash(*)", "Bash(make test; rm -rf /)", "Bash(a && b)", "Bash(a | b)", "Bash($(x))", "Bash(a\nb)", "Write", "Bash()"):
        monkeypatch.setenv("OUTER_LOOP_EXECUTOR_ALLOWED_TOOLS", bad)
        with pytest.raises(ValueError):
            ev.allowed_tools()


def test_executor_model_and_effort_pinning(monkeypatch):
    import pytest
    from outer_loop import executor_vnext as ev
    monkeypatch.delenv("OUTER_LOOP_EXECUTOR_MODEL", raising=False); monkeypatch.delenv("OUTER_LOOP_EXECUTOR_EFFORT", raising=False)
    assert ev.model_flags() == []
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_MODEL", "claude-sonnet-5-5"); monkeypatch.setenv("OUTER_LOOP_EXECUTOR_EFFORT", "medium")
    assert ev.model_flags() == ["--model", "claude-sonnet-5-5", "--effort", "medium"]
    for k, v in (("OUTER_LOOP_EXECUTOR_MODEL", "x; rm"), ("OUTER_LOOP_EXECUTOR_EFFORT", "ludicrous")):
        monkeypatch.setenv(k, v)
        with pytest.raises(ValueError):
            ev.model_flags()
        monkeypatch.setenv("OUTER_LOOP_EXECUTOR_MODEL", "claude-sonnet-5-5"); monkeypatch.setenv("OUTER_LOOP_EXECUTOR_EFFORT", "medium")


def test_structured_report_verdict_is_strict(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT", "1")
    from outer_loop import executor_vnext as ex
    H = "a" * 40
    def rep(**o):
        d = {"status": "COMPLETE", "head_sha": H, "tests": {"command": "make test", "summary": "Ran 8 tests OK"}}; d.update(o)
        return "done\nOUTER_LOOP_REPORT: " + __import__("json").dumps(d)
    ok = {"exit_code": 0, "is_error": False}
    ev = lambda text, head=H, dirty=False, **k: ex.evaluate_report({**ok, "result": text}, head_sha=head, dirty=dirty, **k)[0]
    assert ev(rep()) == "SELF_EVALUATED_PASS"
    assert ev("no report at all") == "INCOMPLETE" and ev("") == "INCOMPLETE"
    assert ev(rep(status="BLOCKED")) == "INCOMPLETE" and ev(rep(status="INCOMPLETE")) == "INCOMPLETE"
    assert ev(rep(head_sha="b" * 40)) == "INCOMPLETE"            # claimed HEAD != real HEAD
    assert ev(rep(), head=None) == "INCOMPLETE" and ev(rep(), dirty=True) == "INCOMPLETE" and ev(rep(), dirty=None) == "INCOMPLETE"
    assert ev(rep(tests={"command": "make test", "summary": "FAILED (errors=7)"})) == "INCOMPLETE"
    assert ev(rep(head_sha="zz")) == "INCOMPLETE"                  # malformed report
    assert ex.evaluate_report({"exit_code": 1, "is_error": False, "result": rep()}, head_sha=H, dirty=False)[0] == "INCOMPLETE"
    assert ev(rep(), need_bmad=True) == "INCOMPLETE"               # bound BMAD playbook but no bmad section
    assert ev(rep(bmad={"steps_completed": ["gather_context", "review"]}), need_bmad=True) == "INCOMPLETE"
    assert ev(rep(bmad={"steps_completed": list(ex.BMAD_STEPS)}), need_bmad=True) == "SELF_EVALUATED_PASS"
    assert "OUTER_LOOP_REPORT" in ex.build_prompt("task", [], "run-1")
