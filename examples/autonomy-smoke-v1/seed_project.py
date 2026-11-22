"""Principal tool: seed the disposable smoke project (RED fixture + approved backlog entry). Idempotent-safe: refuses an existing project.

  python3 examples/autonomy-smoke-v1/seed_project.py --project autonomy-smoke-inventory-2 --approval-dir ~/outer-loop-approval/<project>
Run with the factory .env loaded but WITHOUT git-host tokens (it never needs them).
"""
import argparse, json, os, subprocess, sys
from pathlib import Path
for k in ("OUTER_LOOP_GITHUB_TOKEN", "OUTER_LOOP_GITEA_TOKEN", "OUTER_LOOP_GITEA_URL", "OUTER_LOOP_GITHUB_OWNER"):
    os.environ.pop(k, None)  # never create remote repos for a disposable project
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from outer_loop import git_ops  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--project", required=True); ap.add_argument("--approval-dir", type=Path, required=True)
ap.add_argument("--base", type=Path, default=Path(os.environ.get("OUTER_LOOP_BASE_DIR", "/opt/aipc/meta-outer-loop-system/outer-loop-home")))
a = ap.parse_args()
ws = a.base / "workspace" / a.project
if ws.exists():
    sys.exit(f"refusing: {ws} already exists")
manifest = json.loads((a.approval_dir / "manifest.json").read_text())
if manifest["project_id"] != a.project:
    sys.exit("manifest project_id does not match --project")
git_ops.init_project(a.base, a.project)
for f in ("inventory.py", "Makefile", "AGENTS.md", "tests/test_inventory.py"):
    (ws / f).parent.mkdir(exist_ok=True); (ws / f).write_bytes((HERE / f).read_bytes())
git = lambda *c: subprocess.run(["git", "-c", "user.email=principal@aipc", "-c", "user.name=principal", *c], cwd=ws, check=True, capture_output=True, text=True).stdout.strip()
git("add", "-A"); git("commit", "-qm", "seed autonomy-smoke-v1 fixture (RED: 8 tests, 7 errors)")
entry = {"task_spec_id": "task-1", "confidence": "high", "created_at": "2026-01-01T00:00:00+00:00",
         "objective_summary": "Implement Inventory.reserve/release in inventory.py so all 8 frozen tests pass. Do not edit tests/, Makefile or AGENTS.md.",
         "acceptance_criteria": [{"id": c["id"], "persona_id": "p", "statement": c["statement"], "classification": "structural"} for c in manifest["criteria"]]}
git_ops.write_and_commit_outer_loop_files(ws, {"backlog/task-1.json": git_ops.dump_json(entry)}, message="Principal: approved smoke backlog entry")
print("seeded", a.project, git("rev-parse", "HEAD"))
