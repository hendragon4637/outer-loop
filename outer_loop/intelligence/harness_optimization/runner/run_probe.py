#!/usr/bin/env python3
"""Isolated probe runner for harness optimization (HOPT). Executes tasks; never touches the factory.

For each task in a split it: copies repo/ into a fresh temp dir, writes TASK.md (harness task_instructions +
task description), runs the agent command there with a scrubbed environment and a timeout, THEN copies
hidden_tests/ in (so the agent cannot read them) and runs the grader. The outcome vocabulary matches
harness_probe_record: success | failure | timeout | error | blocked.

  run_probe.py --split probe --oracle                       # reference solution: must pass 100%
  run_probe.py --split probe --null                         # does nothing: must pass 0%
  run_probe.py --split heldout --agent "<cmd>" --harness harness.json

The agent command receives: TASK_FILE (path of TASK.md) and runs with cwd = the work dir.

Known limits (not hidden): same OS user as the caller, so a hostile agent could read the tasks dir; network is
cut only when `unshare -rn` works (recorded per run as `network_isolated`); no git/push credentials are passed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from proxy import AllowlistProxy  # noqa: E402
SAFE_ENV = ("PATH", "LANG", "LC_ALL")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def tree_sha(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(path)).encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def netns_ok() -> bool:
    try:
        return subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def check_isolation(user: str, tasks: Path) -> None:
    """Refuse to run unless the isolation really holds: user exists, firewall rule present, held-out unreadable."""
    def sh(*a):
        return subprocess.run(list(a), capture_output=True).returncode
    if sh("id", user):
        raise SystemExit(f"isolation user {user!r} missing; run isolation/setup_isolation.sh")
    if sh("sudo", "-n", "iptables", "-C", "OUTPUT", "-m", "owner", "--uid-owner", user, "-j", "HOPT_AGENT"):
        raise SystemExit("firewall rule for the agent user missing; run isolation/setup_isolation.sh")
    for f in tasks.glob("*/hidden_tests/*"):
        if sh("sudo", "-n", "-u", user, "test", "-r", str(f)) == 0:
            raise SystemExit(f"agent user can read held-out file {f}; fix directory permissions")
    for f in tasks.glob("*/reference/*"):
        if sh("sudo", "-n", "-u", user, "test", "-r", str(f)) == 0:
            raise SystemExit(f"agent user can read reference solution {f}; fix directory permissions")


def run_task(task_dir: Path, mode: str, agent: str | None, harness: dict, timeout: int, net: bool, iso: dict | None = None) -> dict:
    meta = json.loads((task_dir / "task.json").read_text())
    res = {"task_id": meta["task_id"], "split": meta["split"], "input_sha256": tree_sha(task_dir / "repo"),
           "network_isolated": "uid-firewall+allowlist-proxy" if iso else net, "outcome": "error", "agent_seconds": None, "detail": ""}
    with tempfile.TemporaryDirectory(prefix="hopt-") as tmp:
        work = Path(tmp) / "work"
        shutil.copytree(task_dir / "repo", work)
        task_md = Path(tmp) / "TASK.md"
        task_md.write_text(f"{harness.get('system_prompt', '')}\n\n{harness.get('task_instructions', '')}\n\n"
                           f"## Task: {meta['title']}\n{meta['description']}\n\nEdit only: {', '.join(meta['editable'])}.\n")
        env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
        env.update({"HOME": tmp, "TASK_FILE": str(task_md), "PYTHONDONTWRITEBYTECODE": "1"})
        t0 = time.time()
        try:
            if mode == "oracle":
                shutil.copy(task_dir / "reference" / "lib.py", work / "lib.py")
            elif mode == "agent" and iso:
                proxy = AllowlistProxy(iso["hosts"]).start()
                try:
                    url = f"http://127.0.0.1:{proxy.port}"
                    Path(tmp).chmod(0o755)
                    subprocess.run(["chmod", "-R", "a+rwX", str(work)], check=True)  # agent user must be able to edit the files
                    penv = {**env, "HTTPS_PROXY": url, "HTTP_PROXY": url, "ALL_PROXY": url}
                    penv.update({k: os.environ[k] for k in iso["pass_env"] if k in os.environ})
                    keep = ",".join(sorted(set(penv) - {"PATH", "HOME", "LANG", "LC_ALL"}))
                    # HOME is set inside the shell: sudo would otherwise point it at the agent user's missing home
                    cmd = ["sudo", "-n", "-u", iso["user"], f"--preserve-env={keep}", "bash", "-c", f'export HOME="$PWD"; {agent}']
                    p = subprocess.run(cmd, cwd=work, env=penv, capture_output=True, text=True, timeout=timeout)
                    res["detail"] = f"agent exit {p.returncode}"
                finally:
                    res["proxy"] = proxy.stop()
                    # a timed-out sudo cannot relay SIGKILL, so make sure nothing of the agent user survives
                    subprocess.run(["sudo", "-n", "pkill", "-KILL", "-u", iso["user"]], capture_output=True)
                    # files created by the agent user must be ours again before grading and cleanup
                    subprocess.run(["sudo", "-n", "chown", "-R", f"{os.getuid()}:{os.getgid()}", str(work)], capture_output=True)
            elif mode == "agent":
                cmd = ["unshare", "-rn", "bash", "-c", agent] if net else ["bash", "-c", agent]
                p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
                res["detail"] = f"agent exit {p.returncode}"
            res["agent_seconds"] = round(time.time() - t0, 2)
        except subprocess.TimeoutExpired:
            res.update(outcome="timeout", detail=f"agent exceeded {timeout}s", agent_seconds=timeout)
            return res
        except OSError as e:
            res.update(detail=f"agent could not start: {e}")
            return res
        shutil.copytree(task_dir / "hidden_tests", work / "_hidden_tests")
        try:
            g = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "_hidden_tests"],
                               cwd=work, env=env, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            res.update(outcome="timeout", detail="grader exceeded 60s")
            return res
        res["outcome"] = "success" if g.returncode == 0 else "failure"
        res["grader_tail"] = g.stderr.strip().splitlines()[-1] if g.stderr.strip() else ""
        res["output_sha256"] = sha((work / "lib.py").read_bytes())
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", choices=["probe", "heldout"], required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--oracle", action="store_true")
    g.add_argument("--null", action="store_true")
    g.add_argument("--agent", help="shell command run in the work dir; read $TASK_FILE")
    ap.add_argument("--harness", help="JSON file with the harness components (system_prompt, task_instructions, ...)")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--tasks", default=str(HERE / "tasks"))
    ap.add_argument("--isolated-user", help="run the agent as this OS user (see isolation/setup_isolation.sh); "
                    "its only egress is the allowlisting proxy")
    ap.add_argument("--allow-host", action="append", default=[], help="host the agent may reach on 443 (repeatable)")
    ap.add_argument("--pass-env", action="append", default=[], help="env var NAME to pass to the agent, e.g. an API key (repeatable)")
    args = ap.parse_args()
    if args.isolated_user and not args.agent:
        ap.error("--isolated-user needs --agent")

    harness = json.loads(Path(args.harness).read_text()) if args.harness else {}
    mode = "oracle" if args.oracle else "null" if args.null else "agent"
    net = netns_ok()
    iso = None
    if args.isolated_user:
        check_isolation(args.isolated_user, Path(args.tasks))
        iso = {"user": args.isolated_user, "hosts": args.allow_host, "pass_env": args.pass_env}
    runs = []
    for d in sorted(Path(args.tasks).iterdir()):
        if (d / "task.json").exists() and json.loads((d / "task.json").read_text())["split"] == args.split:
            runs.append(run_task(d, mode, args.agent, harness, args.timeout, net, iso))
    ok = sum(r["outcome"] == "success" for r in runs)
    print(json.dumps({"mode": mode, "split": args.split, "harness_sha256": sha(json.dumps(harness, sort_keys=True).encode()),
                      "network_isolated": net, "passed": ok, "total": len(runs), "runs": runs}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
