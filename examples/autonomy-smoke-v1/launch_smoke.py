"""Principal tool: the ONE manual step. Opens run-1 and delegates a bounded /goal Executor job. Everything after is the autonomy daemon.

  python3 examples/autonomy-smoke-v1/launch_smoke.py --project autonomy-smoke-inventory-2 --approval-dir ~/outer-loop-approval/<project> --thread msg_...
Refuses unless: signed policy verifies against the owner public key and covers this project/manifest; the worker env is strict+sandboxed.
"""
import argparse, hashlib, json, os, sys
from pathlib import Path
for k in ("OUTER_LOOP_GITHUB_TOKEN", "OUTER_LOOP_GITEA_TOKEN", "OUTER_LOOP_GITEA_URL", "OUTER_LOOP_GITHUB_OWNER"):
    os.environ.pop(k, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
ap = argparse.ArgumentParser()
ap.add_argument("--project", required=True); ap.add_argument("--approval-dir", type=Path, required=True)
ap.add_argument("--owner-pubkey", type=Path, required=True); ap.add_argument("--thread", required=True, help="registered Plannotator thread id")
ap.add_argument("--run-id", default="smoke-run-1"); ap.add_argument("--run-number", type=int, default=1, help="factory run-N to open (use N+1 after an escalated run)"); ap.add_argument("--max-turns", type=int, default=60); ap.add_argument("--timeout-s", type=int, default=1800)
ap.add_argument("--base", type=Path, default=Path(os.environ.get("OUTER_LOOP_BASE_DIR", "/opt/aipc/meta-outer-loop-system/outer-loop-home")))
ap.add_argument("--dry-run", action="store_true")
a = ap.parse_args()
os.environ.update(OUTER_LOOP_RUNTIME_GUARDS="strict", OUTER_LOOP_ENABLE_EXECUTOR_VNEXT="1", OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1="1",
                  OUTER_LOOP_SANDBOX_DISABLED="0", OUTER_LOOP_EXECUTOR_STRUCTURED_REPORT="1", OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE=str(a.owner_pubkey))
from outer_loop import autonomy_policy_v1 as pol, executor_vnext as ev, goal_delegation_v1 as gd, graph as G  # noqa: E402
signed = json.loads((a.approval_dir / "policy.signed.json").read_text())
policy = pol.load_verified(signed); pol.validate_shape(policy)            # raises PolicyDenied: bad signature/expired/shape
manifest_bytes = (a.approval_dir / "manifest.json").read_bytes(); manifest = json.loads(manifest_bytes)
if a.project not in policy["projects"] or policy["manifest_sha256"] != pol.manifest_sha256(manifest["criteria"]):
    sys.exit("policy does not cover this project/manifest")
canon = lambda o: hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
g = G.build_graph(G.build_checkpointer(str(a.base / "checkpoints.db")))
if a.dry_run:
    print(json.dumps({"dry_run": True, "policy_id": policy["policy_id"], "expires_at": policy["expires_at"], "budget": policy["budget"]})); sys.exit(0)
_, cfg = G.start_run(g, project_id=a.project, run_number=a.run_number, base_dir=a.base, task_spec_id="task-1")
st = g.get_state(cfg).values
contract = {"schema_version": gd.SCHEMA, "north_star_ref": f"manifest:{a.project}", "north_star_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "task_spec_ref": f"task-spec:{a.project}/task-1", "task_spec_sha256": canon(st["task_spec"]), "manifest_version": f"{a.project}-v1",
            "manifest_sha256": policy["manifest_sha256"], "approval_ref": f"policy:{policy['policy_id']}", "thread_id": a.thread, "run_id": a.run_id,
            "acceptance_criteria": [f"{c['id']} {c['statement']}" for c in manifest["criteria"]],
            "evidence_requirements": ["make test shows 8 tests OK on the committed HEAD", "pinned worktree HEAD commit SHA", "OUTER_LOOP_REPORT final line"]}
task = ("Implement Inventory.reserve(request_key, sku, quantity) -> receipt dict (keys request_key, sku, quantity) and Inventory.release(request_key) "
        "in inventory.py so all 8 tests in tests/test_inventory.py pass (`make test`). Rules: edit ONLY inventory.py; never edit tests/, Makefile or AGENTS.md; "
        "commit with `git add inventory.py` then `git commit` (stage only inventory.py). Coordinate with the Task tool: a Builder (only writer), a Tester "
        "(read-only; runs plain `make test` on the committed HEAD, no pipes/redirects) and an Internal Reviewer. Follow the bound bmad-headless-code-review playbook "
        "(three read-only review layers, triage, present) without asking anyone. Run subagents in the foreground; no ScheduleWakeup or background tasks. "
        "Outer Loop captures exit codes itself; finish with the OUTER_LOOP_REPORT line.")
r = ev.enqueue(a.base, project_id=a.project, run_id=a.run_id, target=f"run-{a.run_number}", task=task, thread_id=a.thread, playbooks=["bmad-headless-code-review"],
               timeout_s=a.timeout_s, max_turns=a.max_turns, goal_contract=contract)
print(json.dumps({"job_id": r["job_id"], "status": r["status"], "policy_id": policy["policy_id"]}))
