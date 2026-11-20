"""Run safe, deterministic factory smoke tests and emit auditable coverage.

Usage: python -m outer_loop.factory_smoke_runner [--output-dir /tmp/new-report]
This command NEVER connects to an AI/LLM provider, production MCP, Plannotator,
GitHub or Gitea; tests create all mutable state under pytest tmp_path.
Reports are written outside the repo to a NEW directory, never overwritten.

The result is a functional *simulation* and NOT live independent acceptance.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any
import xml.etree.ElementTree as ET

MANIFEST = Path(__file__).resolve().parent / "registries" / "factory_smoke_coverage_v1.json"
TEST_FILE = "tests/test_factory_system_smoke.py"
MAX_SECONDS = 300


def sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _allocate_output(path: str | None, repo: Path) -> Path:
    if path is None:
        return Path(tempfile.mkdtemp(prefix="outer-loop-factory-smoke-")).resolve()
    root = Path(path).expanduser().resolve()
    if root == Path("/") or root == Path.home():
        raise ValueError("refusing report output at system root or home")
    # Reports do not belong in source code or production runtime state.
    protected = [repo, Path("/opt/aipc/meta-outer-loop-system")]
    for p in protected:
        if root == p or p in root.parents:
            raise ValueError("report directory must be outside source/runtime")
    if root.exists():
        raise FileExistsError("new report directory required, never overwrite")
    root.mkdir(parents=True, mode=0o700)
    return root


def _test_results(junit: Path) -> dict[str, dict[str, Any]]:
    if not junit.is_file():
        return {}
    root = ET.parse(junit).getroot()
    rows: dict[str, dict[str, Any]] = {}
    for item in root.iter("testcase"):
        name = item.attrib.get("name", "")
        failure = item.find("failure")
        if failure is None:
            failure = item.find("error")
        skipped = item.find("skipped")
        status = "FAIL" if failure is not None else "SKIP" if skipped is not None else "PASS"
        rows[name] = {"status": status,
                      "seconds": float(item.attrib.get("time", "0") or 0),
                      "note": ((failure.text or "")[:400] if failure is not None
                               else (skipped.attrib.get("message", "") if skipped is not None else ""))}
    return rows


def _git_head(repo: Path) -> str:
    cmd = subprocess.run(["git", "rev-parse", "HEAD"],
                         cwd=repo, text=True, capture_output=True, timeout=10, check=False)
    return cmd.stdout.strip() if cmd.returncode == 0 else "UNAVAILABLE"


def build_report(manifest: dict[str, Any], cases: dict[str, dict[str, Any]],
                 *, returncode: int, log_hash: str | None,
                 junit_hash: str | None, git_head: str) -> dict[str, Any]:
    """Pure, testable report construction. Unexecuted checks never pass."""
    rows = []
    for item in manifest["tests"]:
        observed = cases.get(item["name"])
        rows.append({**item, "status": observed["status"] if observed else "NOT_TESTED",
                     "seconds": observed["seconds"] if observed else None,
                     "note": observed["note"] if observed else "no junit testcase"})
    live = [{**item, "status": "NOT_TESTED"} for item
            in manifest["not_verified_by_offline_runner"]]
    all_pass = returncode == 0 and all(item["status"] == "PASS" for item in rows)
    return {
        "schema_version": "factory-smoke-report.v1",
        "produced_at": datetime.now(timezone.utc).isoformat(),
        "source_commit": git_head,
        "verification_class": "offline_isolated_functional_simulation",
        "real_client_used": False, "independent_review_proven": False,
        "production_data_used": False, "factory_lifecycle_auto_enabled": False,
        "status": ("OFFLINE_SMOKE_PASS_NOT_PRODUCTION_E2E" if all_pass
                   else "OFFLINE_SMOKE_INCOMPLETE_OR_FAILED"),
        "pytest_exit_code": returncode,
        "test_log_sha256": log_hash, "junit_sha256": junit_hash,
        "cases": rows, "live_checks": live,
        "counts": {name: sum(item["status"] == name for item in rows)
                   for name in ("PASS", "FAIL", "SKIP", "NOT_TESTED")},
        "interpretation": (
            "A PASS indicates the listed isolated test completed. Synthetic "
            "reviews and transport doubles do not attest real independent roles; "
            "production client, OS sandbox, GUI, merge/deploy, and trusted "
            "approval/test proof remain unverified."
        ),
    }


def report_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Factory system smoke — evidence coverage",
        "",
        "- Verdict: **" + report["status"] + "**",
        "- Mode: " + report["verification_class"],
        "- Source commit: " + report["source_commit"],
        "- Timestamp (UTC): " + report["produced_at"],
        "- Pytest exit code: " + str(report["pytest_exit_code"]),
        "- Test log SHA-256: " + str(report["test_log_sha256"]),
        "- JUnit SHA-256: " + str(report["junit_sha256"]),
        "- Simulated client/review evidence is **not independent approval**.",
        "- Production runtime and user projects were **not touched**.",
        "",
        "## Offline scenarios",
        "",
        "| ID | Outcome | Component | Evidence class |",
        "|---|---|---|---|",
    ]
    for c in report["cases"]:
        lines.append("| " + " | ".join([
            c["id"], c["status"], c["component"], c["evidence_level"],
        ]) + " |")
    lines.extend(["", "## Live/independent gates not exercised", "",
                  "| ID | Status | Gate | Why |",
                  "|---|---|---|---|"])
    for c in report["live_checks"]:
        lines.append("| " + " | ".join([
            c["id"], c["status"], c["component"], c["reason"],
        ]) + " |")
    lines.extend(["", "## Interpretation", "", report["interpretation"], "",
                  "Never infer a real client identity, sandbox guarantee, "
                  "owner approval, quality improvement, merge or deployment "
                  "from this offline report alone.", ""])
    return "\n".join(lines)


def run(output_dir: str | None = None) -> tuple[Path, dict[str, Any]]:
    repo = Path(__file__).resolve().parent.parent
    output = _allocate_output(output_dir, repo)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    log_path = output / "pytest.log"
    junit = output / "junit.xml"
    args = [
        sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
        TEST_FILE, "--junitxml=" + str(junit),
    ]
    env = dict(os.environ)
    # Do not accidentally expose cloud/external service credentials to any
    # pytest module. No network-facing fixtures are enabled in this suite.
    for name in tuple(env):
        u = name.upper()
        if ("TOKEN" in u or "SECRET" in u or "API_KEY" in u or
                u in {"OUTER_LOOP_GITEA_URL", "OUTER_LOOP_WORKER_EXTRA_TARGETS"}):
            env.pop(name, None)
    for name in (
        "OUTER_LOOP_BASE_DIR", "OUTER_LOOP_MCP_BASE_DIR",
        "OUTER_LOOP_REPO_DIR", "OUTER_LOOP_CLAUDE_BIN",
        "OUTER_LOOP_GITHUB_TOKEN", "OUTER_LOOP_GITEA_TOKEN",
    ):
        env.pop(name, None)
    env.update({
        "OUTER_LOOP_RUNTIME_GUARDS": "strict",
        "OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT": "0",
        "OUTER_LOOP_SMOKE_MODE": "offline",
        "OUTER_LOOP_REAL_PROJECT_LEARNING_MODE": "observe",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    })
    try:
        run_result = subprocess.run(
            args, cwd=repo, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=MAX_SECONDS, check=False)
        body = (run_result.stdout + "\n" + run_result.stderr).encode("utf-8", errors="replace")
        exit_code = run_result.returncode
    except subprocess.TimeoutExpired as exc:
        body = ("TIMEOUT after " + str(MAX_SECONDS) + " seconds\n").encode()
        if exc.stdout:
            body += exc.stdout if isinstance(exc.stdout, bytes) else exc.stdout.encode()
        exit_code = 124
    log_path.write_bytes(body)
    log_path.chmod(0o600)
    cases = _test_results(junit)
    report = build_report(
        manifest, cases, returncode=exit_code,
        log_hash=sha256_file(log_path), junit_hash=sha256_file(junit),
        git_head=_git_head(repo))
    json_path = output / "report.json"
    md_path = output / "report.md"
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    md_path.write_text(report_markdown(report), encoding="utf-8")
    json_path.chmod(0o600)
    md_path.chmod(0o600)
    return output, report


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    cli.add_argument("--output-dir", default=None,
                     help="new output directory outside repo/production runtime")
    args = cli.parse_args(argv)
    try:
        path, report = run(args.output_dir)
    except (ValueError, FileExistsError) as exc:
        cli.error(str(exc))
    print(json.dumps({"output_dir": str(path), "status": report["status"],
                      "counts": report["counts"]}, indent=2))
    return 0 if report["status"] == "OFFLINE_SMOKE_PASS_NOT_PRODUCTION_E2E" else 1


if __name__ == "__main__":
    raise SystemExit(main())
