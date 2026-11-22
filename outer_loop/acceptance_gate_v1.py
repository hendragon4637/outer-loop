"""SHA-pinned deterministic acceptance gate.

Runs owner-approved (signed-policy) checks against a clean export of the EXACT
commit, inside the strict bwrap sandbox (no network, no host files, no creds).
Advance authorization (policy) never substitutes for this verification: the
gate result is bound to the commit it actually ran against.
This is deterministic verification, NOT human or model review.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from . import sandbox

RAN = re.compile(r"^Ran (\d+) tests? in", re.M)


def _sha(data: str | bytes) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def _export(worktree: Path, sha: str, dest: Path) -> None:
    raw = subprocess.run(["git", "archive", "--format=tar", sha], cwd=worktree, capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        tar.extractall(dest, filter="data")  # rejects absolute/escaping/special members


def _tree_matches(root: Path, worktree: Path, sha: str) -> bool:
    """The exported tree must equal the committed tree (guards .gitattributes export-ignore/-subst)."""
    listed = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", sha], cwd=worktree, capture_output=True, check=True).stdout
    want = {n for n in listed.decode().split("\0") if n}
    have = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() or p.is_symlink()}
    return want == have


def run_gate(worktree: str | Path, sha: str, policy: dict[str, Any], *, timeout: float = 300) -> dict[str, Any]:
    worktree = Path(worktree)
    if subprocess.run(["git", "cat-file", "-e", sha + "^{commit}"], cwd=worktree).returncode != 0:
        return {"schema_version": "outer-loop-acceptance-gate.v1", "sha": sha, "passed": False,
                "error": "UNKNOWN_COMMIT", "results": [], "gate_sha256": _sha("unknown:" + sha)}
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="gate-") as tmp:
        root = Path(tmp) / "tree"
        root.mkdir()
        _export(worktree, sha, root)
        if not _tree_matches(root, worktree, sha):
            return {"schema_version": "outer-loop-acceptance-gate.v1", "sha": sha, "passed": False,
                    "error": "EXPORT_TREE_MISMATCH", "results": [], "gate_sha256": _sha("mismatch:" + sha)}
        tampered = [p for p, h in sorted((policy.get("frozen_files") or {}).items())
                    if not (root / p).is_file() or _sha((root / p).read_bytes()) != h]
        for cid, argv in sorted(policy["criterion_checks"].items()):
            r = sandbox.strict_artifact_run(argv, cwd=root, timeout=timeout)
            out = (r.stdout or "") + (r.stderr or "")
            ran = RAN.search(out)
            ok = r.returncode == 0 and bool(ran) and int(ran.group(1)) >= 1 and "OK" in out
            results.append({"criterion_id": cid, "argv": argv, "pass": ok, "returncode": r.returncode,
                            "tests_run": int(ran.group(1)) if ran else 0, "output_sha256": _sha(out),
                            "output_tail": out[-300:]})
        suite = None
        if policy.get("suite_command"):
            r = sandbox.strict_artifact_run(policy["suite_command"], cwd=root, timeout=timeout)
            out = (r.stdout or "") + (r.stderr or "")
            ran = RAN.search(out)
            n = int(ran.group(1)) if ran else 0
            suite = {"returncode": r.returncode, "tests_run": n, "output_sha256": _sha(out),
                     "pass": r.returncode == 0 and n >= int(policy.get("min_tests", 1)) and "OK" in out}
    passed = (not tampered and all(x["pass"] for x in results)
              and (suite is None or suite["pass"]))
    record = {"schema_version": "outer-loop-acceptance-gate.v1", "sha": sha, "passed": passed,
              "frozen_files_tampered": tampered, "results": results, "suite": suite,
              "independent_human_or_model_review": False}
    record["gate_sha256"] = _sha(json.dumps(record, sort_keys=True))
    return record
