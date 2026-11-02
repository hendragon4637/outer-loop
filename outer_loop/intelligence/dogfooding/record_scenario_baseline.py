#!/usr/bin/env python3
"""Run the scenario suite in isolation, record each result in FIES, and publish a regression dataset.

This is step 3-4 of the dogfooding mission (DOGFOODING_SELF_IMPROVEMENT.md section 11): a pinned baseline
of "the current factory against its own regression suite". Each scenario becomes one FIES event
(`scenario.result`) and one regression case in `factory-regression-scenarios@<version>` (immutable).

Isolation: the suite runs against a throwaway base dir, with provider API keys, tokens and the pinned
`OPENCODE_BINARY` neutralised, so it cannot touch real data, call a paid model or start the real opencode.
Scenarios 1 and 2 then skip their LLM step (printed as `SKIP:`), which is recorded, not hidden.

  python outer_loop/intelligence/dogfooding/record_scenario_baseline.py --base-dir <outer-loop-home> [--repo <repo>] [--version 0.1]
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = next(p for p in HERE.parents if (p / "outer_loop" / "intelligence" / "store.py").exists())
spec = importlib.util.spec_from_file_location("fies_store_baseline", REPO / "outer_loop" / "intelligence" / "store.py")
store_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store_mod)

LINE = re.compile(r"^\s+(PASS/SKIP|FAIL)\s+(\d+)\.\s+(.*\S)\s*$")
NEUTRALISE = ["GOOGLE_API_KEY", "OPENCODE_API_KEY", "OUTER_LOOP_GITHUB_TOKEN", "OUTER_LOOP_GITEA_TOKEN",
              "OUTER_LOOP_MCP_TOKEN", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "OPENAI_API_KEY"]


def run_suite(repo: Path, scratch: Path) -> tuple[int, str]:
    env = dict(os.environ)
    env.update({k: "" for k in NEUTRALISE})
    env.update({"OUTER_LOOP_PROVIDER": "anthropic",
                "OUTER_LOOP_BASE_DIR": str(scratch / "base"), "OUTER_LOOP_MCP_BASE_DIR": str(scratch / "base"),
                "OPENCODE_BINARY": "/nonexistent/opencode", "PYTHONUNBUFFERED": "1",
                "OUTER_LOOP_PORT_RANGE_START": "45000", "OUTER_LOOP_PORT_RANGE_END": "45999"})
    env.pop("ANTHROPIC_API_KEY", None)  # unset (not blank): scenarios 1-2 skip only when the key is absent
    p = subprocess.run([sys.executable, "-m", "outer_loop.scenarios.run_all"], cwd=repo, env=env,
                       capture_output=True, text=True, timeout=3000)
    return p.returncode, p.stdout + p.stderr


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-dir", required=True, help="FIES base dir (real data goes here)")
    ap.add_argument("--repo", default=str(REPO), help="repo whose scenarios to run (default: this one)")
    ap.add_argument("--version", default="0.1")
    ap.add_argument("--project-id", default="factory-self-improvement")
    args = ap.parse_args()
    repo = Path(args.repo).resolve()
    commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip() or "unknown"
    dirty = bool(subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout.strip())

    with tempfile.TemporaryDirectory(prefix="ol-baseline-") as scratch:
        code, out = run_suite(repo, Path(scratch))
    summary = out.split("SUMMARY", 1)[-1] if "SUMMARY" in out else ""
    results = [(int(m.group(2)), m.group(3), m.group(1)) for line in summary.splitlines() if (m := LINE.match(line))]
    skips = [l for l in out.splitlines() if l.startswith("SKIP:")]
    if len(results) != 33:
        print(f"expected 33 scenario results, parsed {len(results)}; nothing recorded", file=sys.stderr)
        print(out[-1500:], file=sys.stderr)
        return 2

    store = store_mod.FIESStore(args.base_dir)
    cases = []
    for n, name, res in results:
        status = "pass" if res == "PASS/SKIP" else "fail"
        skipped_llm = n in (1, 2) and bool(skips)
        ev = store.record_event("scenario.result", {
            "scenario_no": n, "name": name, "status": status, "commit": commit, "repo_dirty": dirty,
            "skipped_llm_step": skipped_llm, "capability": "scenario-regression", "domain": ["software-engineering"],
        }, project_id=args.project_id, run_id=f"baseline-{commit[:12]}")
        cases.append({
            "case_id": f"reg-scenario-{n:02d}",
            "source": {"type": "factory_execution_event", "event_id": ev["event_id"], "event_type": "scenario.result",
                       "payload_sha256": ev.get("payload_sha256")},
            "domain": ["software-engineering"], "capability": "scenario-regression",
            "inputs": {"command": "python -m outer_loop.scenarios.run_all", "scenario_no": n, "name": name,
                       "isolated": True, "skipped_llm_step": skipped_llm},
            "expectations": {"scenario_passes": True, "baseline_status": status,
                             "note": "executable regression expectation (exit 0), not a quality label"},
            "review": {"status": "deterministic_regression_baseline", "reviewers": ["scenario-suite"],
                       "human_ratified": False, "baseline_commit": commit},
            "tags": ["regression", "baseline", "candidate"],
        })
    failed = [c["inputs"]["name"] for c in cases if c["expectations"]["baseline_status"] == "fail"]
    ds = store.publish_dataset("factory-regression-scenarios", args.version,
                               "Baseline regression suite: 33 scenarios of the factory itself, pinned to one commit.",
                               cases, manifest={"baseline_commit": commit, "repo_dirty": dirty, "suite_exit_code": code,
                                                "failed": failed, "llm_skips": len(skips), "gold_status": "not_gold",
                                                "isolation": "temp base dir; API keys/tokens blanked; OPENCODE_BINARY pinned off"})
    store.record_event("baseline.recorded", {"dataset": f"factory-regression-scenarios@{args.version}",
                                             "sha256": ds["content_sha256"], "commit": commit, "repo_dirty": dirty,
                                             "scenarios": len(results), "failed": failed, "llm_skips": len(skips)},
                       project_id=args.project_id, run_id=f"baseline-{commit[:12]}")
    print(f"commit {commit[:12]} dirty={dirty} exit={code} scenarios={len(results)} failed={failed} llm_skips={len(skips)}")
    print(f"published factory-regression-scenarios@{args.version} sha256={ds['content_sha256']}")
    return 0 if not failed and code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
