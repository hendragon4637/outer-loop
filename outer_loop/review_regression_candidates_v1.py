"""Evidence-backed *candidate* regression tests from internal review findings.

Review/Executor text is untrusted: recording a finding never grants authority,
writes application tests, asserts independent review or promotes a playbook.
A separate authenticated reviewer can later attach eligible findings via the
existing learning_evidence / FIES path; that path is intentionally unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = "outer-loop-review-regression-candidate.v1"
PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
RUN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
SHA = re.compile(r"^[a-f0-9]{40,64}$")
CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
EVIDENCE = re.compile(r"^[A-Za-z0-9._/-]{1,240}$")
MAX_EVIDENCE = 64 * 1024 * 1024
SECRET = re.compile(r"(?i)(github_pat_|ghp_[A-Za-z0-9]{12,}|sk-[A-Za-z0-9]{12,}|-----BEGIN|bearer\s+\S+|password\s*[:=]|api[_-]?key\s*[:=])")


def _id(value: str, pattern: re.Pattern, field: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"unsafe {field}")
    return value


def record(base_dir: str | Path, *, project_id: str, run_id: str, commit_sha: str,
           evidence_path: str, finding_code: str, summary: str,
           proposed_test: str) -> dict[str, Any]:
    """Record immutable, deduplicated candidate with a hash of real Executor evidence.

    evidence_path is relative to executor-evidence/<project>/<run>, and the
    referenced file must already exist. Caller-authored text is NOT trusted
    evidence of an actual defect; the linked file may be audited later.
    """
    project = _id(project_id, PROJECT, "project")
    run = _id(run_id, RUN, "run")
    sha = _id(commit_sha, SHA, "commit SHA")
    code = _id(finding_code, CODE, "finding code")
    rel = _id(evidence_path, EVIDENCE, "evidence path")
    if any(part in (".", "..") for part in Path(rel).parts) or Path(rel).is_absolute():
        raise ValueError("unsafe evidence path traversal")
    for name, value in (("summary", summary), ("proposed_test", proposed_test)):
        if not isinstance(value, str) or not 5 <= len(value.strip()) <= 400 or SECRET.search(value):
            raise ValueError(f"{name} must be 5..400 chars without secrets")
    base = Path(base_dir).resolve(strict=True)
    evidence_root = base / "executor-evidence"
    project_root = evidence_root / project
    run_root = project_root / run
    if any(p.is_symlink() for p in (evidence_root, project_root, run_root)):
        raise ValueError("symlinked evidence directories are forbidden")
    scope = run_root.resolve(strict=True)
    if not scope.is_relative_to(base):
        raise ValueError("evidence scope escapes factory base")
    source = scope
    for segment in Path(rel).parts:
        source = source / segment
        if source.is_symlink():
            raise ValueError("symlinked evidence paths are forbidden")
    if not source.is_file() or source.stat().st_size > MAX_EVIDENCE:
        raise ValueError("missing or oversized evidence")
    if not source.resolve(strict=True).is_relative_to(scope):
        raise ValueError("evidence escapes run directory")
    evidence_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    identity = {"project_id": project, "run_id": run, "commit_sha": sha,
                "finding_code": code, "evidence_sha256": evidence_hash}
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    dest_dir = base / ".autonomy" / "review-regression-candidates" / project
    if any(p.is_symlink() for p in (base / ".autonomy",
                                   base / ".autonomy" / "review-regression-candidates",
                                   dest_dir)):
        raise ValueError("symlinked candidate store is forbidden")
    dest_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = dest_dir / (key + ".json")
    entry = {
        "schema_version": SCHEMA, "candidate_id": "rrc-" + key[:32],
        "identity": identity, "evidence_ref": f"executor-evidence:{project}/{run}/{rel}",
        "summary": summary.strip(), "proposed_test": proposed_test.strip(),
        "review_type": "internal_untrusted", "independent_review_verified": False,
        "regression_test_created": False, "learning_eligibility": "pending_independent_review",
        "auto_promotion": False,
    }
    data = (json.dumps(entry, indent=2, sort_keys=True) + "\n").encode()
    try:
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if dest.read_bytes() != data:
            raise ValueError("candidate identity conflict; preserve earlier review record")
        return {**entry, "duplicate": True}
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    return {**entry, "duplicate": False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record one internal review finding as a proposed regression test")
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--project", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--evidence", required=True, help="path inside project's executor-evidence/run directory")
    parser.add_argument("--code", required=True)
    parser.add_argument("--summary", required=True)
    parser.add_argument("--proposed-test", required=True)
    args = parser.parse_args(argv)
    try:
        result = record(args.base, project_id=args.project, run_id=args.run, commit_sha=args.sha,
                        evidence_path=args.evidence, finding_code=args.code,
                        summary=args.summary, proposed_test=args.proposed_test)
    except (ValueError, OSError) as exc:
        print(f"REGRESSION CANDIDATE REJECTED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
