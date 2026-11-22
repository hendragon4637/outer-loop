"""Render the frozen manifest + UNSIGNED policy for the smoke project. The owner reviews and signs it.

  python3 examples/autonomy-smoke-v1/make_policy.py --days 7 --out-dir /tmp/smoke-approval
"""
import argparse, hashlib, json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from outer_loop import autonomy_policy_v1 as pol  # noqa: E402

CRITERIA = [
    ("C01", "initial available quantities remain correct", "test_initial_availability"),
    ("C02", "reservation decrements stock and returns deterministic receipt", "test_reservation_deducts"),
    ("C03", "replay of identical request key is idempotent", "test_idempotency"),
    ("C04", "insufficient stock changes nothing", "test_insufficient_stock"),
    ("C05", "zero/negative quantities are refused", "test_nonpositive_quantity"),
    ("C06", "release restores stock exactly once", "test_release_restores_once"),
    ("C07", "conflicting request key is rejected", "test_conflicting_idempotency_key_fails"),
    ("C08", "unknown SKU is rejected", "test_unknown_item_rejected"),
]


def build(days: int, project: str = "autonomy-smoke-inventory") -> tuple[dict, dict]:
    crit = [{"id": i, "statement": s} for i, s, _ in CRITERIA]
    manifest = {"manifest_id": "autonomy-smoke-inventory-v1", "project_id": project, "criteria": crit}
    policy = {
        "schema_version": pol.SCHEMA, "policy_id": f"{project}-v1-policy", "tier": "autonomous_low_risk",
        "projects": [project], "manifest_sha256": pol.manifest_sha256(crit),
        "allowed_path_prefixes": ["inventory.py"],
        "frozen_files": {f: hashlib.sha256((HERE / f).read_bytes()).hexdigest()
                         for f in ("tests/test_inventory.py", "Makefile", "AGENTS.md")},
        "criterion_checks": {i: ["python3", "-m", "unittest", f"tests.test_inventory.InventorySmokeAcceptance.{t}"]
                             for i, _, t in CRITERIA},
        "suite_command": ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"], "min_tests": 8,
        "budget": {"max_runs": 3, "max_repair_attempts": 2},
        "risk": {"disposable": True, "network": False, "credentials": False, "deployment": False, "raib_promotion": False},
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(),
    }
    return manifest, policy


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--days", type=int, default=7); ap.add_argument("--project", default="autonomy-smoke-inventory"); ap.add_argument("--out-dir", type=Path, required=True)
    a = ap.parse_args()
    m, p = build(a.days, a.project)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    (a.out_dir / "manifest.json").write_text(json.dumps(m, indent=2, sort_keys=True))
    (a.out_dir / "policy.unsigned.json").write_text(json.dumps(p, indent=2, sort_keys=True))
    print("manifest_sha256", p["manifest_sha256"]); print("policy_sha256", hashlib.sha256(pol.canonical(p)).hexdigest())
