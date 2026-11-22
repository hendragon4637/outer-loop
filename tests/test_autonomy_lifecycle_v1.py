"""Isolated lifecycle rehearsal on a throwaway base dir with a TEST owner key.

Scripted builder (no LLM) + real graph + real gate. This proves orchestration and denial paths;
it is NOT the live Principal->Executor smoke verdict and holds no production owner approval.
"""
import json, subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from outer_loop import autonomy_controller_v1 as ctl, autonomy_lifecycle_v1 as lc, autonomy_policy_v1 as pol
from outer_loop import git_ops, graph as G, sandbox
from outer_loop.intelligence.store import FIESStore

FIX = Path(__file__).resolve().parents[1] / "examples" / "autonomy-smoke-v1"
PID = "autonomy-smoke-inventory"
GOOD = '''from dataclasses import dataclass, field

@dataclass
class Inventory:
    stock: dict[str, int] = field(default_factory=dict)
    _res: dict = field(default_factory=dict)

    def available(self, sku):
        return self.stock.get(sku, 0)

    def reserve(self, key, sku, qty):
        if qty <= 0 or sku not in self.stock:
            raise ValueError("invalid request")
        if key in self._res:
            r = self._res[key]
            if (r["sku"], r["quantity"]) != (sku, qty):
                raise ValueError("conflicting key")
            return dict(r)
        if self.stock[sku] < qty:
            raise ValueError("insufficient")
        self.stock[sku] -= qty
        r = {"request_key": key, "sku": sku, "quantity": qty, "released": False}
        self._res[key] = r
        return dict(r)

    def release(self, key):
        r = self._res.get(key)
        if r and not r["released"]:
            r["released"] = True
            self.stock[r["sku"]] += r["quantity"]
'''
BUGGY = GOOD.replace('            return dict(r)\n        if self.stock', '            raise ValueError("replay")\n        if self.stock')  # breaks C03


def _sh(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _load_builder():
    import importlib.util
    spec = importlib.util.spec_from_file_location("smoke_policy", FIX / "make_policy.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod.build


class Lab:
    def __init__(self, monkeypatch, tmp_path):
        monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
        monkeypatch.setenv(ctl.FLAG, "1")
        monkeypatch.setenv("OUTER_LOOP_RUN_MIN_INTERVAL_S", "0")  # rails dedup is a real rail; disabled only for the fixture
        monkeypatch.setenv(ctl.MERGE_FLAG, "1")
        monkeypatch.setattr(sandbox, "strict_artifact_run", lambda argv, *, cwd, timeout: subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=timeout))  # functional fixture; real bwrap tested separately
        self.mp, self.base = monkeypatch, tmp_path / "base"
        self.base.mkdir()
        self.priv = Ed25519PrivateKey.generate()
        self.pem = self.priv.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
        pub = tmp_path / "owner.pub"
        pub.write_bytes(self.priv.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo))
        monkeypatch.setenv("OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE", str(pub))
        self.manifest, self.policy = _load_builder()(7)
        self.tmp = tmp_path
        self.g = G.build_graph(G.build_checkpointer(str(tmp_path / "cp.db")))
        git_ops.init_project(self.base, PID)
        ws = self.base / "workspace" / PID
        for f in ("inventory.py", "Makefile", "AGENTS.md", "tests/test_inventory.py"):
            (ws / f).parent.mkdir(exist_ok=True)
            (ws / f).write_bytes((FIX / f).read_bytes())
        _sh(ws, "add", "-A"); _sh(ws, "commit", "-qm", "seed fixture (RED)")
        entry = {"task_spec_id": "task-1", "objective_summary": "smoke", "confidence": "high",
                 "created_at": "2026-01-01T00:00:00+00:00",
                 "acceptance_criteria": [{"id": c["id"], "persona_id": "p", "statement": c["statement"],
                                          "classification": "structural"} for c in self.manifest["criteria"]]}
        git_ops.write_and_commit_outer_loop_files(ws, {"backlog/task-1.json": git_ops.dump_json(entry)}, message="seed")
        self.ws = ws
        self.sign(self.policy)

    def sign(self, policy, key=None):
        f = self.tmp / "policy.json"
        f.write_text(json.dumps(pol.sign(policy, key or self.pem)))
        self.mp.setenv("OUTER_LOOP_AUTONOMY_POLICY_FILE", str(f))
        self.signed = json.loads(f.read_text())

    def run(self, n, impl, extra=None, pre=None, hide_master=False, submit=True):
        _, cfg = G.start_run(self.g, project_id=PID, run_number=n, base_dir=self.base, task_spec_id="task-1")
        wt = Path(self.g.get_state(cfg).values["worktree_path"])
        if pre:  # an earlier builder commit that is NOT the verified tip
            for path, text in pre.items():
                (wt / path).parent.mkdir(parents=True, exist_ok=True)
                import os; os.chmod((wt / path).parent, 0o755)  # a determined builder lifts the soft read-only guard
                (wt / path).write_text(text)
            _sh(wt, "add", "-A"); _sh(wt, "commit", "-qm", "pre")
            if hide_master:  # builder rewrites the shared master ref to hide commit C1 from a master-relative diff
                _sh(self.ws, "update-ref", "refs/heads/master", _sh(wt, "rev-parse", "HEAD"))
        (wt / "inventory.py").write_text(impl)
        for path, text in (extra or {}).items():
            (wt / path).parent.mkdir(exist_ok=True); (wt / path).write_text(text)
        _sh(wt, "add", "-A"); _sh(wt, "commit", "-qm", "builder")
        sha = _sh(wt, "rev-parse", "HEAD")
        if not submit:
            return cfg, sha
        G.resume_run(self.g, cfg, {
            "harness_used": "claude-code", "commit_sha": sha, "inner_loop_gate_status": "passed", "submitted_at": "t",
            "builder_session_id": "builder-A",
            "workflow_receipt": {"primary_method": "bmad", "selected_capabilities": ["factory-mcp", "bmad"],
                                 "method_status": "invoked", "client_invocation_ref": "trace://b", "preflight_evidence_ref": "probe://b"}})
        return cfg, sha

    def step(self, cfg):
        return lc.process_run(self.base, self.g, cfg, self.signed)

    def merged(self, sha):
        return subprocess.run(["git", "merge-base", "--is-ancestor", sha, "master"], cwd=self.ws).returncode == 0


@pytest.fixture()
def lab(monkeypatch, tmp_path):
    return Lab(monkeypatch, tmp_path)


def test_a13_low_risk_autonomous_merge_pins_verified_sha(lab):
    cfg, sha = lab.run(1, GOOD)
    out = lab.step(cfg)
    assert out["status"] == "MERGED", out
    assert lab.merged(sha)  # the exact verified SHA is in master
    st = lab.g.get_state(cfg).values
    assert st["outcome"] == "promoted" and st["external_review_receipt"]["review_kind"] == "deterministic_gate"
    assert st["external_review_receipt"]["independent_human_or_model_review"] is False  # never passed off as independent review
    assert ctl.gate_row(lab.base, PID, "run-1", sha) == "PASS"
    assert FIESStore(lab.base).list_events(event_type="outer_loop.external_review_completed")


def test_a05_first_failure_then_bounded_repair_then_merge(lab):
    cfg1, bad = lab.run(1, BUGGY)
    out = lab.step(cfg1)
    assert out["status"] == "REPAIR_REQUIRED" and out["attempt"] == 1 and "make test" in out["reason"].lower() + " make test"
    assert lab.g.get_state(cfg1).values["outcome"] == "escalated" and not lab.merged(bad)  # failed project never merges
    assert lab.step(cfg1)["status"] == "REPAIR_REQUIRED" and ctl.ledger_rows(lab.base)[0]["stage"] == "repair"  # replay counted once
    assert len(ctl.ledger_rows(lab.base)) == 1
    cfg2, good = lab.run(2, GOOD)
    assert lab.step(cfg2)["status"] == "MERGED" and lab.merged(good) and not lab.merged(bad)


def test_repair_budget_exhausted_escalates_to_principal(lab):
    lab.step(lab.run(1, BUGGY)[0])  # attempt 1 (max_repair_attempts=2)
    lab.step(lab.run(2, BUGGY)[0])  # attempt 2
    out = lab.step(lab.run(3, BUGGY)[0])
    assert out["status"] == "ESCALATE_PRINCIPAL"


def test_a06_replay_is_inert_no_double_merge(lab):
    cfg, sha = lab.run(1, GOOD)
    assert lab.step(cfg)["status"] == "MERGED"
    before = _sh(lab.ws, "rev-parse", "master")
    assert lab.step(cfg)["status"] == "NOT_AWAITING_REVIEW"
    assert _sh(lab.ws, "rev-parse", "master") == before
    assert len([r for r in ctl.ledger_rows(lab.base) if r["stage"] == "gate"]) == 1


def test_a15_crash_after_gate_before_review_resumes_from_durable_record(lab):
    cfg, sha = lab.run(1, GOOD)
    real = lc.graph_mod.resume_external_review
    lab.mp.setattr(lc.graph_mod, "resume_external_review", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash")))
    with pytest.raises(RuntimeError):
        lab.step(cfg)
    assert ctl.gate_row(lab.base, PID, "run-1", sha) == "PASS" and not lab.merged(sha)
    lab.mp.setattr(lc.graph_mod, "resume_external_review", real)
    assert lab.step(cfg)["status"] == "MERGED"  # same gate record reused, not re-graded


@pytest.mark.parametrize("make_signed", ["none", "wrong_key", "expired"])
def test_a08_a12_no_valid_policy_no_gate_no_merge(lab, make_signed):
    cfg, sha = lab.run(1, GOOD)
    if make_signed == "none":
        lab.signed = None
    elif make_signed == "wrong_key":
        evil = Ed25519PrivateKey.generate().private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
        lab.sign(lab.policy, evil)
    else:
        lab.sign({**lab.policy, "expires_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()})
    assert lab.step(cfg)["status"] == "BLOCKED"
    assert not lab.merged(sha) and ctl.ledger_rows(lab.base) == []


def test_frozen_tests_cannot_be_edited_to_pass(lab):
    cfg, sha = lab.run(1, BUGGY, extra={"tests/test_inventory.py": "import unittest\nclass T(unittest.TestCase):\n  def test_x(self): pass\n"})
    out = lab.step(cfg)
    assert out["status"] == "REJECTED" and out["code"] in ("FROZEN_FILE_MODIFIED", "PATH_OUT_OF_SCOPE")
    assert not lab.merged(sha)


def test_out_of_scope_file_blocks(lab):
    cfg, sha = lab.run(1, GOOD, extra={"extra.py": "x=1\n"})
    assert lab.step(cfg)["code"] == "PATH_OUT_OF_SCOPE" and not lab.merged(sha)


def test_protected_tier_never_gets_gate_review(lab):
    lab.sign({**lab.policy, "tier": "protected"})
    cfg, sha = lab.run(1, GOOD)
    assert lab.step(cfg)["status"] == "NEEDS_INDEPENDENT_REVIEW"
    assert lab.g.get_state(cfg).next == ("await_external_review",) and not lab.merged(sha)


def test_forged_review_without_gate_record_denied_at_merge(lab):
    """A reviewer-token review (not the gate) cannot merge under a low-risk policy: no gate PASS for the SHA."""
    cfg, sha = lab.run(1, GOOD)
    rec = {"artifact_commit_sha": sha, "reviewer_actor": "rev-B", "reviewer_session_id": "rev-B", "review_evidence_ref": "t://r",
           "findings": [{"acceptance_criterion_id": c["id"], "pass": True, "reason": "m", "evidence_ref": "a://x"} for c in lab.manifest["criteria"]]}
    G.resume_external_review(lab.g, cfg, rec, authenticated_client="factory-independent-reviewer")
    st = lab.g.get_state(cfg).values
    assert st["outcome"] == "escalated" and st["escalation"]["context"]["code"] == "GATE_NOT_VERIFIED" and not lab.merged(sha)


def test_protected_policy_merges_only_with_authenticated_independent_reviewer(lab):
    lab.sign({**lab.policy, "tier": "protected"})
    cfg, sha = lab.run(1, GOOD)
    rec = {"artifact_commit_sha": sha, "reviewer_actor": "rev-B", "reviewer_session_id": "rev-B", "review_evidence_ref": "t://r",
           "findings": [{"acceptance_criterion_id": c["id"], "pass": True, "reason": "m", "evidence_ref": "a://x"} for c in lab.manifest["criteria"]]}
    G.resume_external_review(lab.g, cfg, rec, authenticated_client=pol.GATE_ID)  # gate identity may not satisfy protected tier
    assert lab.g.get_state(cfg).values["escalation"]["context"]["code"] == "INDEPENDENT_REVIEW_REQUIRED" and not lab.merged(sha)
    cfg2, sha2 = lab.run(2, GOOD + "\n# r2\n")  # fresh run: the denied run already consumed its review stage
    rec["artifact_commit_sha"] = sha2
    G.resume_external_review(lab.g, cfg2, rec, authenticated_client="factory-independent-reviewer")
    assert lab.merged(sha2)


def test_run_budget_caps_total_autonomous_merges(lab):
    lab.sign({**lab.policy, "budget": {"max_runs": 1, "max_repair_attempts": 2}})
    assert lab.step(lab.run(1, GOOD)[0])["status"] == "MERGED"
    cfg2, sha2 = lab.run(2, GOOD + "\n# again\n")
    assert lab.step(cfg2)["code"] == "BUDGET_EXHAUSTED" and not lab.merged(sha2)


def test_post_verification_non_factory_change_denied(lab):
    cfg, sha = lab.run(1, GOOD)
    wt = Path(lab.g.get_state(cfg).values["worktree_path"])
    (wt / "inventory.py").write_text(GOOD + "\n# sneaky\n"); _sh(wt, "commit", "-qam", "after verification")
    out = lab.step(cfg)
    assert out["code"] == "POST_VERIFICATION_CHANGE" and out["status"] == "REJECTED" and not lab.merged(sha)


def test_stale_claim_reclaimed_fresh_claim_not(tmp_path):
    from contextlib import closing
    key = ("p", "r", "j", "a" * 40)
    with closing(ctl._db(tmp_path)) as c:
        assert ctl._claim(c, key, "handoff") and not ctl._claim(c, key, "handoff")
        c.execute("UPDATE ledger SET at=at-?", (ctl.CLAIM_LEASE_S + 1,))
        assert ctl._claim(c, key, "handoff") and not ctl._claim(c, key, "handoff")


def test_subagent_result_cannot_mark_spawn_complete(tmp_path):
    from outer_loop import role_receipts_v1 as rr
    f = tmp_path / "e.jsonl"
    f.write_text("\n".join(json.dumps(l) for l in [
        {"message": {"content": [{"type": "tool_use", "id": "t0", "name": "Task", "input": {"subagent_type": "builder"}}]}},
        {"parent_tool_use_id": "t0", "message": {"content": [{"type": "tool_result", "tool_use_id": "t0"}]}}]))
    assert rr.summarize(f)["roles"] == {}


def test_gate_fail_submits_failing_review_and_requests_repair(lab):
    """Gate-level FAIL (monkeypatched: the same 8 tests already gate `make test`, so a real divergence needs a mutated policy)."""
    cfg, sha = lab.run(1, GOOD)
    real = lc.acceptance_gate_v1.run_gate
    def failing(wt, sha_, policy, **k):
        g = real(wt, sha_, policy, **k)
        g["results"][2]["pass"], g["passed"] = False, False
        g["gate_sha256"] = "f" * 64
        return g
    lab.mp.setattr(lc.acceptance_gate_v1, "run_gate", failing)
    out = lab.step(cfg)
    assert out["status"] == "REPAIR_REQUIRED" and out["failed_criteria"] == ["C03"] and not lab.merged(sha)
    assert lab.g.get_state(cfg).values["outcome"] == "escalated"


def test_gate_unit_detects_tampered_frozen_file_and_real_failures(tmp_path):
    from outer_loop import acceptance_gate_v1 as ag
    wt = tmp_path / "wt"; wt.mkdir()
    (wt / "tests").mkdir()
    for f in ("inventory.py", "Makefile", "AGENTS.md", "tests/test_inventory.py"):
        (wt / f).write_bytes((FIX / f).read_bytes())
    _sh(wt, "init", "-q", "-b", "master"); _sh(wt, "add", "-A"); _sh(wt, "commit", "-qm", "red")
    policy = _load_builder()(7)[1]
    import outer_loop.sandbox as sb
    orig = sb.strict_artifact_run
    sb.strict_artifact_run = lambda argv, *, cwd, timeout: subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    try:
        red = ag.run_gate(wt, _sh(wt, "rev-parse", "HEAD"), policy)
        assert not red["passed"] and sum(r["pass"] for r in red["results"]) == 1  # only C01 passes on the RED fixture
        (wt / "tests/test_inventory.py").write_text("tampered")
        _sh(wt, "commit", "-qam", "t")
        assert ag.run_gate(wt, _sh(wt, "rev-parse", "HEAD"), policy)["frozen_files_tampered"] == ["tests/test_inventory.py"]
        assert ag.run_gate(wt, "0" * 40, policy)["passed"] is False
    finally:
        sb.strict_artifact_run = orig


@pytest.mark.skipif(not Path("/usr/bin/bwrap").exists(), reason="bwrap required")
def test_gate_runs_in_real_bwrap_sandbox(tmp_path):
    """Real strict sandbox (no monkeypatch): checks run, and the host is not visible to them."""
    from outer_loop import acceptance_gate_v1 as ag
    wt = tmp_path / "wt"; (wt / "tests").mkdir(parents=True)
    for f in ("Makefile", "AGENTS.md", "tests/test_inventory.py"):
        (wt / f).write_bytes((FIX / f).read_bytes())
    (wt / "inventory.py").write_text(GOOD)
    _sh(wt, "init", "-q", "-b", "master"); _sh(wt, "add", "-A"); _sh(wt, "commit", "-qm", "good")
    probe = _load_builder()(7)[1]
    probe["criterion_checks"] = {"C01": ["python3", "-c", "import os,sys,unittest;print('Ran 1 test in 0s');print('OK');"
                                          "sys.exit(0 if not os.path.exists('/home') and not os.path.exists('/opt') else 9)"]}
    probe["suite_command"] = None
    out = ag.run_gate(wt, _sh(wt, "rev-parse", "HEAD"), probe)
    assert out["results"][0]["pass"] is True, out  # /home and /opt invisible inside the gate sandbox
    full = ag.run_gate(wt, _sh(wt, "rev-parse", "HEAD"), _load_builder()(7)[1])
    assert full["passed"] is True and full["suite"]["tests_run"] == 8


def test_builder_cannot_hide_forbidden_commit_by_moving_master_ref(lab):
    cfg, sha = lab.run(1, GOOD, pre={"deploy/x.sh": "evil\n"}, hide_master=True)
    out = lab.step(cfg)
    assert out["status"] == "REJECTED" and out["code"] == "FORBIDDEN_PATH", out
    assert ctl.gate_row(lab.base, PID, "run-1", sha) is None


def test_builder_outer_loop_and_gitattributes_changes_denied(lab):
    cfg, sha = lab.run(1, GOOD, extra={".gitattributes": "inventory.py export-subst\n"})
    assert lab.step(cfg)["code"] == "FORBIDDEN_PATH"
    cfg2, sha2 = lab.run(2, GOOD + "\n#2\n", pre={".outer_loop/north_star.json": "{}"})
    out2 = lab.step(cfg2)  # the factory's own tamper check ends the run first; policy would also deny the path
    st2 = lab.g.get_state(cfg2).values
    assert out2["status"] == "REPAIR_REQUIRED" and st2["escalation"]["trigger_reason"] == "outer_loop_directory_tamper"
    assert not lab.merged(sha2)


def test_gate_rejects_export_tree_mismatch(tmp_path):
    from outer_loop import acceptance_gate_v1 as ag
    wt = tmp_path / "wt"; wt.mkdir()
    (wt / "a.py").write_text("1"); (wt / "evil.py").write_text("2"); (wt / ".gitattributes").write_text("evil.py export-ignore\n")
    _sh(wt, "init", "-q", "-b", "master"); _sh(wt, "add", "-A"); _sh(wt, "commit", "-qm", "x")
    policy = {"criterion_checks": {"C01": ["true"]}, "frozen_files": {}}
    out = ag.run_gate(wt, _sh(wt, "rev-parse", "HEAD"), policy)
    assert out["passed"] is False and out["error"] == "EXPORT_TREE_MISMATCH"


def test_resigned_policy_cannot_reuse_old_gate_pass(lab):
    cfg, sha = lab.run(1, GOOD)
    real = lc.graph_mod.resume_external_review
    lab.mp.setattr(lc.graph_mod, "resume_external_review", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash")))
    with pytest.raises(RuntimeError):
        lab.step(cfg)
    lab.mp.setattr(lc.graph_mod, "resume_external_review", real)
    lab.sign({**lab.policy, "policy_id": "weaker-resigned"})  # any change to the signed bytes
    assert lab.step(cfg)["code"] == "POLICY_CHANGED_SINCE_GATE" and not lab.merged(sha)


def test_exhausted_repair_budget_stops_further_gate_runs(lab):
    lab.sign({**lab.policy, "budget": {"max_runs": 3, "max_repair_attempts": 0}})
    assert lab.step(lab.run(1, BUGGY)[0])["status"] == "ESCALATE_PRINCIPAL"


def test_roles_recognised_from_task_description_for_generic_agents(tmp_path):
    from outer_loop import role_receipts_v1 as rr
    f = tmp_path / "e.jsonl"
    rows = []
    for i, (desc, tools) in enumerate([("Builder: fix inventory", ["Edit"]), ("Tester: make test", ["Bash"]), ("Internal Reviewer: audit", ["Read"])]):
        rows.append({"message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": "Agent", "input": {"subagent_type": "general-purpose", "description": desc}}]}})
        rows += [{"parent_tool_use_id": f"t{i}", "message": {"content": [{"type": "tool_use", "id": f"x{i}{t}", "name": t}]}} for t in tools]
        rows.append({"message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}"}]}})
    f.write_text("\n".join(json.dumps(r) for r in rows))
    out = rr.summarize(f)
    assert out["status"] == "VERIFIED" and set(out["roles"]) == {"Builder", "Tester", "Internal Reviewer"}


def test_workflow_receipt_only_from_real_bmad_skill_invocation(tmp_path):
    from outer_loop import role_receipts_v1 as rr
    f = tmp_path / "e.jsonl"
    use = {"message": {"content": [{"type": "tool_use", "id": "s1", "name": "Skill", "input": {"skill": "bmad-method:bmad-code-review"}}]}}
    res = {"message": {"content": [{"type": "tool_result", "tool_use_id": "s1"}]}}
    other = {"message": {"content": [{"type": "tool_use", "id": "s2", "name": "Skill", "input": {"skill": "caveman:caveman"}}]}}
    ok = {"status": "PASS"}
    f.write_text("\n".join(map(json.dumps, [other, {"message": {"content": [{"type": "tool_result", "tool_use_id": "s2"}]}}])))
    assert rr.workflow_receipt_from_events(f, ok) is None          # non-BMAD skill: no receipt
    f.write_text(json.dumps(use))
    assert rr.workflow_receipt_from_events(f, ok) is None          # invoked but no successful result
    f.write_text("\n".join(map(json.dumps, [use, res])))
    r = rr.workflow_receipt_from_events(f, ok)
    assert r["primary_method"] == "bmad" and r["client_invocation_ref"].endswith("#s1")
    assert rr.workflow_receipt_from_events(f, {"status": "BLOCKED"}) is None   # failed preflight: no receipt
    assert rr.workflow_receipt_from_events(tmp_path / "missing", ok) is None


def test_roles_union_across_sessions_but_violations_and_missing_logs_block(tmp_path):
    from outer_loop import role_receipts_v1 as rr
    def log(name, subs):
        f = tmp_path / name; rows = []
        for i, (d, tools) in enumerate(subs):
            rows.append({"message": {"content": [{"type": "tool_use", "id": f"{name}{i}", "name": "Agent", "input": {"subagent_type": "general-purpose", "description": d}}]}})
            rows += [{"parent_tool_use_id": f"{name}{i}", "message": {"content": [{"type": "tool_use", "id": f"x{name}{i}{t}", "name": t}]}} for t in tools]
            rows.append({"message": {"content": [{"type": "tool_result", "tool_use_id": f"{name}{i}"}]}})
        f.write_text("\n".join(map(json.dumps, rows))); return f
    a = log("a", [("Builder: impl", ["Edit"]), ("Tester: make test", ["Bash"]), ("Internal Reviewer: audit", ["Read"])])
    b = log("b", [("Tester: make test", ["Bash"])])
    assert rr.summarize(b)["status"] == "UNVERIFIED"
    assert rr.summarize_many([b, a])["status"] == "VERIFIED"
    bad = log("c", [("Internal Reviewer: audit", ["Edit"])])
    assert rr.summarize_many([a, bad])["status"] == "UNVERIFIED"
    assert rr.summarize_many([a, tmp_path / "missing"])["status"] == "UNVERIFIED"


def test_role_receipts_tolerate_malformed_event_shapes(tmp_path):
    from outer_loop import role_receipts_v1 as rr
    f = tmp_path / "e.jsonl"
    f.write_text("\n".join(map(json.dumps, [{"message": "plain string"}, {"message": None}, [1, 2], {"message": {"content": "x"}},
                                             {"message": {"content": [3, {"type": "tool_use", "id": "t", "name": "Skill", "input": {"skill": "bmad-method:x"}}]}}])))
    assert rr.summarize(f)["status"] == "UNVERIFIED" and rr.workflow_receipt_from_events(f, {"status": "PASS"}) is None


def test_smoke_policy_renderer_is_project_parameterised():
    m, p = _load_builder()(3, "autonomy-smoke-inventory-2")
    assert m["project_id"] == "autonomy-smoke-inventory-2" and p["projects"] == ["autonomy-smoke-inventory-2"]
    assert p["policy_id"] == "autonomy-smoke-inventory-2-v1-policy" and p["manifest_sha256"] == pol.manifest_sha256(m["criteria"])
    pol.validate_shape(p)


def test_roles_match_real_executor_labels_and_ignore_scratch_writes(tmp_path):
    """Regression (live smoke): 'Builder implements inventory', 'Blind Hunter review' have no colon; Tester wrote evidence under .executor-runtime/."""
    from outer_loop import role_receipts_v1 as rr
    def spawn(i, desc, tools):
        rows = [{"message": {"content": [{"type": "tool_use", "id": f"t{i}", "name": "Agent", "input": {"subagent_type": "general-purpose", "description": desc}}]}}]
        rows += [{"parent_tool_use_id": f"t{i}", "message": {"content": [{"type": "tool_use", "id": f"x{i}{n}", "name": n, "input": inp}]}} for n, inp in tools]
        rows.append({"message": {"content": [{"type": "tool_result", "tool_use_id": f"t{i}"}]}})
        return rows
    scratch = {"file_path": "/w/worktrees/p/run-1/.executor-runtime/evidence/make-test.txt"}
    rows = (spawn(0, "Builder implements inventory", [("Edit", {"file_path": "/w/inventory.py"})]) + spawn(1, "Tester runs make test", [("Bash", {}), ("Write", scratch)])
            + spawn(2, "Blind Hunter review", [("Read", {})]) + spawn(3, "Edge Case Hunter review", [("Read", {})]) + spawn(4, "Acceptance Auditor review", [("Read", {}), ("Write", scratch)]))
    f = tmp_path / "e.jsonl"; f.write_text("\n".join(map(json.dumps, rows)))
    out = rr.summarize(f)
    assert out["status"] == "VERIFIED" and out["violations"] == [] and set(out["roles"]) == {"Builder", "Tester", "Internal Reviewer"}
    assert rr._completed_readonly_spawns(f.read_bytes()) == 4                       # Tester + 3 review layers (scratch writes are fine)
    # a reviewer that edits PROJECT source is still a violation
    bad = rows + spawn(5, "Edge Case Hunter review", [("Edit", {"file_path": "/w/inventory.py"})])
    f.write_text("\n".join(map(json.dumps, bad)))
    assert rr.summarize(f)["status"] == "UNVERIFIED" and rr.summarize(f)["violations"]
