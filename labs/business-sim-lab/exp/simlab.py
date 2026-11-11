#!/usr/bin/env python3
"""Thin CLI over the Business Simulation Laboratory (not an orchestrator): list, scenarios, run, results, export, cancel.

Every run is a transient `systemd-run --user` unit with MemoryMax=3G, MemorySwapMax=0, CPUQuota=200%, TasksMax=128 and a runtime cap.
Results go to $LAB/results/exp/<run_id>/. No network listener, no service, no FIES writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import time
from pathlib import Path

LAB = Path(os.environ.get("LAB", "/home/aipc/business-sim-lab"))
EXP = Path(__file__).resolve().parent
RUNS = LAB / "results" / "exp"
SCENARIOS = {
    "mesa-market-v1": {"simulator": "mesa", "venv": "mesa", "script": "mesa_market_exp.py", "args": ["--seeds", "{seeds}"], "default_seeds": ",".join(str(s) for s in range(1, 21))},
    "simpy-capacity-v1": {"simulator": "simpy", "venv": "simpy", "script": "simpy_capacity_exp.py", "args": ["--seeds", "{seeds}"], "default_seeds": ",".join(str(s) for s in range(1, 21))},
    "marketplace-discovery-v2": {"simulator": "magentic-marketplace", "venv": "marketplace", "script": "marketplace_validate.py", "args": [], "default_seeds": ""},
}
LIMIT = ["systemd-run", "--user", "--quiet", "--collect", "-p", "MemoryMax=3G", "-p", "MemorySwapMax=0", "-p", "CPUQuota=200%", "-p", "TasksMax=128", "-p", "NoNewPrivileges=yes", "-p", "RuntimeMaxSec=300s"]


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def cmd_list(_):
    print(json.dumps([{"simulator": s, "venv_present": (LAB / "environments" / s.split("-")[0] / ".venv").exists() or (LAB / "environments" / v / ".venv").exists()}
                      for s, v in (("vending-bench", "vending"), ("mesa", "mesa"), ("simpy", "simpy"), ("magentic-marketplace", "marketplace"))], indent=1))


def cmd_scenarios(_):
    print(json.dumps({k: {"simulator": v["simulator"], "default_seeds": v["default_seeds"]} for k, v in SCENARIOS.items()}, indent=1))


def cmd_run(a):
    sc = SCENARIOS[a.scenario]; rid = f"{a.scenario}-{int(time.time())}"; d = RUNS / rid; d.mkdir(parents=True)
    out = d / "result.json"; py = LAB / "environments" / sc["venv"] / ".venv" / "bin" / "python"
    args = [x.format(seeds=a.seeds or sc["default_seeds"]) for x in sc["args"]]
    env = ["/usr/bin/env", "-i", "PATH=/usr/bin:/bin", f"HOME={LAB}/environments/marketplace/home", "PYTHONNOUSERSITE=1"] if sc["venv"] == "marketplace" else []
    cmd = [*LIMIT, f"--unit=simlab-{rid}", "--wait", "--pipe"] if not a.detach else [*LIMIT, f"--unit=simlab-{rid}"]
    cmd += [*env, str(py), str(EXP / sc["script"]), *args, "--out", str(out)]
    (d / "request.json").write_text(json.dumps({"scenario": a.scenario, "seeds": a.seeds or sc["default_seeds"], "unit": f"simlab-{rid}", "detached": a.detach}) + "\n")
    p = subprocess.run(cmd, capture_output=True, text=True)
    (d / "stdout.txt").write_text(p.stdout); (d / "stderr.txt").write_text(p.stderr)
    print(json.dumps({"run_id": rid, "returncode": p.returncode, "result": str(out), "detached": a.detach}))
    return p.returncode


def cmd_results(a):
    d = RUNS / a.run_id
    print(json.dumps({"files": {p.name: _sha(p) for p in sorted(d.iterdir()) if p.is_file()}, "result_present": (d / "result.json").exists()}, indent=1))


def cmd_export(a):
    d = RUNS / a.run_id; tgz = RUNS / f"{a.run_id}.tar.gz"
    with tarfile.open(tgz, "w:gz") as t:
        t.add(d, arcname=a.run_id)
    print(json.dumps({"archive": str(tgz), "sha256": _sha(tgz)}))


def cmd_cancel(a):
    unit = json.loads((RUNS / a.run_id / "request.json").read_text())["unit"]
    r = subprocess.run(["systemctl", "--user", "stop", f"{unit}.service"], capture_output=True, text=True)
    print(json.dumps({"unit": unit, "returncode": r.returncode, "stderr": r.stderr.strip()[:200]}))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__); sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(f=cmd_list); sub.add_parser("scenarios").set_defaults(f=cmd_scenarios)
    r = sub.add_parser("run"); r.add_argument("scenario", choices=sorted(SCENARIOS)); r.add_argument("--seeds"); r.add_argument("--detach", action="store_true"); r.set_defaults(f=cmd_run)
    for n, f in (("results", cmd_results), ("export", cmd_export), ("cancel", cmd_cancel)):
        s = sub.add_parser(n); s.add_argument("run_id"); s.set_defaults(f=f)
    a = ap.parse_args(argv); return a.f(a) or 0


if __name__ == "__main__":
    sys.exit(main())
