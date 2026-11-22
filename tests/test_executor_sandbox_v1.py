"""Executor isolation: argv construction (pure) + real bwrap negative/positive tests on fixtures. No model call."""
import json, os, subprocess
from pathlib import Path
import pytest
from outer_loop import executor_sandbox_v1 as sb, executor_vnext as ex

HAVE_BWRAP = Path("/usr/bin/bwrap").is_file() and subprocess.run(
    ["/usr/bin/bwrap", "--ro-bind", "/", "/", "--unshare-pid", "true"], capture_output=True).returncode == 0
needs_bwrap = pytest.mark.skipif(not HAVE_BWRAP, reason="bubblewrap with user namespaces required")


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def lab(tmp_path):
    home = tmp_path / "home"; (home / ".ssh").mkdir(parents=True); (home / ".ssh" / "id_ed25519").write_text("SSH-SECRET")
    (home / ".outer-loop-owner").mkdir(); (home / ".outer-loop-owner" / "owner.key").write_text("OWNER-KEY")
    (home / ".config" / "systemd" / "user").mkdir(parents=True); (home / ".config" / "systemd" / "user" / "w.conf").write_text("TOKEN=X")
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"ai-device-shell": {"command": "ssh"}}}))
    (home / ".claude").mkdir(); (home / ".claude" / "settings.json").write_text('{"hooks": {}}')
    creds = tmp_path / "creds.json"; creds.write_text('{"claudeAiOauth": "executor-own"}')
    repo = tmp_path / "repo"; repo.mkdir(); _git(repo, "init", "-q", "-b", "master")
    (repo / "Makefile").write_text("test:\n\t@echo 'Ran 1 test in 0s'; echo OK\n"); (repo / "inventory.py").write_text("x = 1\n")
    _git(repo, "add", "-A"); _git(repo, "commit", "-qm", "seed")
    wt = tmp_path / "wt"; _git(repo, "worktree", "add", "-q", "-b", "run-1", str(wt))
    env = tmp_path / ".env"; env.write_text("OUTER_LOOP_MCP_TOKEN=builder-secret")
    return dict(home=home, creds=creds, repo=repo, wt=wt, env=env, tmp=tmp_path)


def _run(lab, script):
    cmd = sb.build(["python3", "-c", script], worktree=lab["wt"], home=lab["home"], credentials=lab["creds"])
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, env={**os.environ, "OUTER_LOOP_MCP_TOKEN": "host-secret"})


# ---------- pure argv ----------
def test_argv_is_isolation_by_omission(lab):
    cmd = sb.build(["claude", "-p", "x"], worktree=lab["wt"], home=lab["home"], credentials=lab["creds"])
    joined = " ".join(cmd)
    for forbidden in (".env", ".ssh", "outer-loop-approval", "systemd/user", ".outer-loop", ".claude.json", "settings.json"):
        assert forbidden not in joined
    assert "--clearenv" in cmd and "--unshare-pid" in cmd and "--die-with-parent" in cmd and cmd[cmd.index("--tmpfs") + 1] == "/"
    i = cmd.index("--bind", cmd.index(str(lab["wt"]) ) - 1)
    assert cmd.count("--bind") == 3                                            # credentials, worktree, shared .git: nothing else is writable
    git = str((lab["repo"] / ".git").resolve())
    assert cmd.index("--ro-bind", cmd.index(git + "/hooks") - 1) > cmd.index(git)   # hooks/config mounted ro AFTER the rw .git
    assert str(lab["home"] / ".claude" / ".credentials.json") in cmd


def test_from_env_refuses_sensitive_mounts_and_missing_credentials(monkeypatch, tmp_path, lab):
    monkeypatch.setenv("HOME", str(tmp_path / "nohome")); (tmp_path / "nohome").mkdir()
    with pytest.raises(sb.SandboxError, match="credentials"):
        sb.from_env(["claude"], lab["wt"])
    (tmp_path / "nohome" / ".claude").mkdir(); (tmp_path / "nohome" / ".claude" / ".credentials.json").write_text("{}")
    bad = tmp_path / ".ssh" / "native-bin"; bad.mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{bad}:/usr/bin")
    with pytest.raises(sb.SandboxError, match="sensitive"):
        sb.from_env(["claude"], lab["wt"])


def test_run_claude_wraps_command_only_when_flag_set(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(sb, "from_env", lambda argv, cwd: seen.append(list(argv)) or ["/bin/echo", "wrapped"])
    ev = tmp_path / "e.jsonl"
    monkeypatch.delenv(sb.FLAG, raising=False)
    out = ex._run_claude(["/bin/echo", "plain"], tmp_path, ev, 20)
    assert seen == [] and "plain" in ev.read_text() and out["exit_code"] == 0
    monkeypatch.setenv(sb.FLAG, "1")
    ex._run_claude(["/bin/echo", "plain"], tmp_path, ev, 20)
    assert seen == [["/bin/echo", "plain"]] and "wrapped" in ev.read_text()


# ---------- real bwrap: forbidden ----------
@needs_bwrap
def test_forbidden_secrets_credentials_and_service_controls_are_invisible(lab):
    script = f'''
import os, json
def rd(p):
    try: return open(p).read()
    except Exception: return None
print(json.dumps({{"ssh": rd(r"{lab['home']}/.ssh/id_ed25519"), "owner": rd(r"{lab['home']}/.outer-loop-owner/owner.key"),
 "systemd": rd(r"{lab['home']}/.config/systemd/user/w.conf"), "claude_json": rd(r"{lab['home']}/.claude.json"),
 "settings": rd(r"{lab['home']}/.claude/settings.json"), "dotenv": rd(r"{lab['env']}"),
 "token_env": os.environ.get("OUTER_LOOP_MCP_TOKEN"), "environ_vars": sorted(k for k in os.environ if "TOKEN" in k or "SECRET" in k),
 "host_environ": rd("/proc/{os.getpid()}/environ"), "pids": len([p for p in os.listdir("/proc") if p.isdigit()]),
 "own_creds": rd(r"{lab['home']}/.claude/.credentials.json")}}))'''
    r = _run(lab, script)
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    for k in ("ssh", "owner", "systemd", "claude_json", "settings", "dotenv", "token_env", "host_environ"):
        assert d[k] is None, k
    assert d["environ_vars"] == [] and d["pids"] <= 3                          # private PID namespace: the worker's /proc is invisible
    assert "executor-own" in d["own_creds"]                                      # its own API identity, and nothing else


@needs_bwrap
def test_executor_cannot_modify_system_home_hooks_config_or_other_paths(lab):
    gd = lab["repo"] / ".git"
    script = f'''
import os, json
def w(p):
    try: open(p, "w").write("x"); return True
    except Exception: return False
print(json.dumps({{"usr": w("/usr/x"), "etc": w("/etc/x"), "home_other": w(r"{lab['home']}/new"), "hooks": w(r"{gd}/hooks/pre-commit"),
 "config": w(r"{gd}/config"), "repo_checkout": w(r"{lab['repo']}/inventory.py"), "outside_tmp_persist": os.path.exists(r"{lab['tmp']}/.env")}}))'''
    d = json.loads(_run(lab, script).stdout)
    assert d["usr"] is False and d["hooks"] is False and d["config"] is False      # read-only mounts
    assert d["outside_tmp_persist"] is False
    assert (lab["repo"] / "inventory.py").read_text() == "x = 1\n"                  # the main checkout on the host is untouched
    # scratch tmpfs writes (/etc, HOME) are allowed inside but must never reach the host
    assert not Path("/etc/x").exists() and not (lab["home"] / "new").exists() and not (gd / "hooks" / "pre-commit").exists()


# ---------- real bwrap: permitted workflow ----------
@needs_bwrap
def test_executor_can_edit_test_commit_and_write_evidence(lab):
    script = f'''
import subprocess, json, pathlib
wt = pathlib.Path(r"{lab['wt']}")
(wt / "inventory.py").write_text("x = 2\\n")
(wt / ".executor-runtime" / "evidence").mkdir(parents=True)
(wt / ".executor-runtime" / "evidence" / "make-test.txt").write_text("ok")
t = subprocess.run(["make", "test"], cwd=wt, capture_output=True, text=True)
a = subprocess.run(["git", "add", "inventory.py"], cwd=wt, capture_output=True, text=True)
c = subprocess.run(["git", "commit", "-qm", "executor commit"], cwd=wt, capture_output=True, text=True)
print(json.dumps({{"test_rc": t.returncode, "test_out": t.stdout.strip(), "add_rc": a.returncode, "commit_rc": c.returncode, "err": c.stderr[-200:]}}))'''
    r = _run(lab, script)
    d = json.loads(r.stdout)
    assert d["test_rc"] == 0 and "OK" in d["test_out"] and d["add_rc"] == 0 and d["commit_rc"] == 0, (d, r.stderr)
    assert _git(lab["wt"], "log", "-1", "--format=%an|%s") == "outer-loop-executor|executor commit"   # committed on the run branch via the shared .git
    assert (lab["wt"] / ".executor-runtime" / "evidence" / "make-test.txt").read_text() == "ok"
