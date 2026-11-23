"""Generate UNSIGNED canary policy only; Owner signs it separately on Mac."""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from outer_loop import autonomy_policy_v1 as pol

CRITERIA = [
    ("C01", "empty input returns empty list", "test_empty"),
    ("C02", "trim and lowercase tags", "test_normalize"),
    ("C03", "deduplicate and sort tags", "test_deduplicate_and_sort"),
]


def build(days: int = 1, project: str = "factory-canary-001"):
    assert 1 <= days <= 7
    criteria = [{"id": x, "statement": y} for x, y, _ in CRITERIA]
    manifest = {"manifest_id": "factory-e2e-canary-v1", "project_id": project,
                "criteria": criteria}
    policy = {
        "schema_version": pol.SCHEMA, "policy_id": f"{project}-v1-policy",
        "tier": "autonomous_low_risk", "projects": [project],
        "manifest_sha256": pol.manifest_sha256(criteria),
        "allowed_path_prefixes": ["canary.py"],
        "frozen_files": {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                         for name in ("tests/test_canary.py", "tests/__init__.py",
                                      "Makefile", "AGENTS.md")},
        "criterion_checks": {i: ["python3", "-m", "unittest",
                                f"tests.test_canary.CanaryAcceptance.{method}"]
                             for i, _, method in CRITERIA},
        "suite_command": ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"],
        "min_tests": 3, "budget": {"max_runs": 1, "max_repair_attempts": 1},
        "risk": {"disposable": True, "network": False, "credentials": False,
                 "deployment": False, "raib_promotion": False},
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(),
    }
    pol.validate_shape(policy)
    return manifest, policy


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--project", default="factory-canary-001")
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()
    manifest, policy = build(args.days, args.project)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    (args.out_dir / "policy.unsigned.json").write_text(json.dumps(policy, indent=2, sort_keys=True))
    print("manifest_sha256", policy["manifest_sha256"])
    print("policy_sha256", hashlib.sha256(pol.canonical(policy)).hexdigest())
