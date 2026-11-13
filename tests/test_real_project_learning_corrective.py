"""Corrective tests for PR #83 real-project learning integration (offline, deterministic)."""
from __future__ import annotations

import ast
import json
import multiprocessing
import sqlite3
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from outer_loop import graph as G
from outer_loop import learning_evidence as le
from outer_loop import mcp_roles, mcp_server, nodes, promoter, rails
from outer_loop.intelligence.store import FIESStore, canonical_json, sha256_text
from outer_loop.runtime_guardrails import RuntimeGuardViolation

# real strict lifecycle helpers (pytest puts tests/ on sys.path)
from test_strict_lifecycle import _build, _rev, _seed, _sub, env  # noqa: F401

SHA_A = "a" * 40
SHA_B = "b" * 40
MODE = "OUTER_LOOP_REAL_PROJECT_LEARNING_MODE"
BUDGET = "OUTER_LOOP_REAL_PROJECT_LEARNING_BUDGET"


def receipt(**overrides):
    values = {
        "project_id": "project-1", "source_kind": "promotion", "source_id": "feature/demo:bbbbbbbbbbbb",
        "milestone_kind": "gated_promotion", "base_sha": SHA_A, "head_sha": SHA_B,
        "verification": "pass", "independent_review": "not_run",
        "test_evidence_refs": ["test:make-test"], "provenance_hashes": {"candidate": SHA_B},
        "test_outcomes": {"passed": 2, "failed": 0, "skipped": 0, "total": 2},
        "created_at": "2026-11-13T00:00:00+00:00",
    }
    values.update(overrides)
    return le.build_receipt(**values)


def finding(**o):
    base = {"kind": "verified_defect", "evidence_ref": "review:defect-1", "summary": "a defect"}
    base.update(o)
    return base


def counts(base):
    return FIESStore(base).summary()["counts"]


# ======================= HIGH-1: capture never bypasses lock release =======================

class _Recorder:
    def __init__(self):
        self.calls = []


def _node_patches(monkeypatch, tmp_path, calls):
    monkeypatch.setattr(nodes.git_ops, "write_and_commit_outer_loop_files", lambda *a, **k: None)
    monkeypatch.setattr(nodes.git_ops, "promote_run", lambda *a, **k: SHA_B)
    monkeypatch.setattr(nodes, "_rails_finish", lambda *a, **k: calls.append("rails_finish"))


def _state(tmp_path, **o):
    ws = tmp_path / "workspace" / "p1"
    st = {"project_id": "p1", "run_number": 3, "workspace_path": str(ws), "worktree_path": str(tmp_path / "wt"),
          "run_branch": "run-3", "submission": {"commit_sha": SHA_B}, "task_spec": {"acceptance_criteria": []}}
    st.update(o)
    return st


def _cfg(tmp_path):
    return {"configurable": {"base_dir": str(tmp_path)}}


def test_disabled_node_outputs_identical_to_legacy_and_touch_nothing(monkeypatch, tmp_path):
    monkeypatch.delenv(MODE, raising=False)
    calls = []
    _node_patches(monkeypatch, tmp_path, calls)

    def boom(*a, **k):
        raise AssertionError("git must not be called when learning is disabled")
    monkeypatch.setattr(nodes.git_ops, "run_git", boom)
    assert nodes.promote(_state(tmp_path), _cfg(tmp_path)) == {"outcome": "promoted", "promoted_commit_sha": SHA_B}
    assert nodes.escalate(_state(tmp_path), _cfg(tmp_path)) == {"outcome": "escalated"}
    assert calls == ["rails_finish", "rails_finish"]
    assert not (tmp_path / "intelligence").exists()
    assert nodes._capture_run_learning(_state(tmp_path), tmp_path, verification="pass") is None


def test_rails_finish_runs_before_capture(monkeypatch, tmp_path):
    monkeypatch.setenv(MODE, "observe")
    order = []
    _node_patches(monkeypatch, tmp_path, order)
    monkeypatch.setattr(nodes.git_ops, "run_git", lambda *a, **k: SHA_A)
    real = le.capture_if_enabled

    def spy(*a, **k):
        order.append("capture")
        return real(*a, **k)
    monkeypatch.setattr(le, "capture_if_enabled", spy)
    out = nodes.promote(_state(tmp_path), _cfg(tmp_path))
    assert order == ["rails_finish", "capture"]
    assert out["learning_evidence"]["recorded"] is True
    order.clear()
    nodes.escalate(_state(tmp_path), _cfg(tmp_path))
    assert order == ["rails_finish", "capture"]


@pytest.mark.parametrize("failure", ["capture_raises", "bad_workspace", "non_dict_finding", "bad_mode"])
def test_capture_failures_never_raise_and_lock_is_released(monkeypatch, tmp_path, failure):
    monkeypatch.setenv(MODE, "bogus" if failure == "bad_mode" else "observe")
    calls = []
    _node_patches(monkeypatch, tmp_path, calls)
    state = _state(tmp_path)
    if failure == "capture_raises":
        monkeypatch.setattr(nodes.git_ops, "run_git", lambda *a, **k: SHA_A)
        monkeypatch.setattr(le, "capture_if_enabled", lambda *a, **k: (_ for _ in ()).throw(OSError("/secret/path boom")))
    elif failure == "bad_workspace":
        state["submission"] = {}
        state["workspace_path"] = str(tmp_path / "does" / "not" / "exist")
    elif failure == "non_dict_finding":
        monkeypatch.setattr(nodes.git_ops, "run_git", lambda *a, **k: SHA_A)
        state["evaluation_findings"] = ["not-a-dict"]
    else:
        monkeypatch.setattr(nodes.git_ops, "run_git", lambda *a, **k: SHA_A)
    for fn, key in ((nodes.promote, "promoted"), (nodes.escalate, "escalated")):
        calls.clear()
        out = fn(dict(state), _cfg(tmp_path))
        assert out["outcome"] == key
        assert calls == ["rails_finish"]
        info = out["learning_evidence"]
        assert info["status"] == "recording_failed" and info["recorded"] is False
        assert "/" not in info["error"] and " " not in info["error"]  # type name only


# ---- promoter ----

def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _repo(base: Path, *, makefile: str | None) -> Path:
    ws = base / "workspace" / "p1"
    ws.mkdir(parents=True)
    _git(ws, "init", "-b", "master")
    _git(ws, "config", "user.email", "t@example.invalid")
    _git(ws, "config", "user.name", "T")
    if makefile is not None:
        (ws / "Makefile").write_text(makefile)
    (ws / "app.txt").write_text("base\n")
    _git(ws, "add", ".")
    _git(ws, "commit", "-m", "base")
    _git(ws, "switch", "-c", "feature/x")
    (ws / "app.txt").write_text("candidate\n")
    _git(ws, "commit", "-am", "cand")
    _git(ws, "switch", "master")
    return ws


@pytest.fixture()
def promo(monkeypatch):
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")
    released = []
    monkeypatch.setattr(promoter.rails, "admit_promotion", lambda *a, **k: {"run_number": 1})
    monkeypatch.setattr(promoter.rails, "release_run", lambda *a, **k: released.append(k.get("outcome")))
    monkeypatch.setattr(promoter.git_ops, "_maybe_push", lambda *a, **k: None)
    return released


OK_MAKE = "test:\n\t@echo '1 test passed'\n"


def test_promoter_disabled_record_and_log_have_no_learning_key(monkeypatch, tmp_path, promo):
    monkeypatch.delenv(MODE, raising=False)
    _repo(tmp_path, makefile=OK_MAKE)
    rec = promoter.promote(tmp_path, "p1", "feature/x", source="local")
    assert rec["status"] == "promoted" and "learning_evidence" not in rec
    logged = json.loads((tmp_path / ".rails" / "promotions.jsonl").read_text().splitlines()[-1])
    assert "learning_evidence" not in logged
    assert not (tmp_path / "intelligence").exists()


def test_promoter_capture_failure_still_returns_record(monkeypatch, tmp_path, promo):
    monkeypatch.setenv(MODE, "observe")
    _repo(tmp_path, makefile=OK_MAKE)
    monkeypatch.setattr(le, "capture_if_enabled", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    rec = promoter.promote(tmp_path, "p1", "feature/x", source="local")
    assert rec["status"] == "promoted"
    assert promo == ["promoted"]


def test_promoter_refusal_other_codes_record_nothing(monkeypatch, tmp_path, promo):
    monkeypatch.setenv(MODE, "observe")
    _repo(tmp_path, makefile=None)  # no Makefile -> VERIFY_REQUIRED
    with pytest.raises(promoter.PromotionRefused, match="VERIFY_REQUIRED"):
        promoter.promote(tmp_path, "p1", "feature/x", source="local")
    with pytest.raises(promoter.PromotionRefused, match="FETCH"):
        promoter.promote(tmp_path, "p1", "feature/missing", source="local")
    assert le.query_candidates(tmp_path)["items"] == []
    assert counts(tmp_path)["milestone_receipts"] == 0


def test_promoter_verify_failed_refusal_uses_candidate_not_merge_result(monkeypatch, tmp_path, promo):
    monkeypatch.setenv(MODE, "observe")
    ws = _repo(tmp_path, makefile="test:\n\t@exit 1\n")
    candidate = _git(ws, "rev-parse", "feature/x")
    master = _git(ws, "rev-parse", "master")
    with pytest.raises(promoter.PromotionRefused, match="VERIFY_FAILED"):
        promoter.promote(tmp_path, "p1", "feature/x", source="local")
    rows = le.query_candidates(tmp_path)["items"]
    assert len(rows) == 1
    row = rows[0]
    assert row["head_sha"] == candidate and row["base_sha"] == master and row["verification"] == "fail"
    stored = FIESStore(tmp_path).get_milestone_receipt(row["receipt_id"])
    assert stored["provenance_hashes"]["candidate_sha"] == candidate
    assert stored["provenance_hashes"]["merge_result_sha"] != candidate
    assert stored["milestone_kind"] == "gated_promotion_rejected"


def test_ungated_promote_from_github_unchanged_when_disabled(monkeypatch, tmp_path):
    monkeypatch.delenv(MODE, raising=False)
    monkeypatch.setattr(mcp_server, "BASE_DIR", tmp_path)
    monkeypatch.setattr(mcp_server.promoter_mod, "enabled", lambda: False)
    monkeypatch.setattr(mcp_server.git_ops, "promote_from_github", lambda *a, **k: SHA_B)
    out = mcp_server.promote_from_github.__wrapped__("p1", "feature/x")
    assert out == {"project_id": "p1", "branch_name": "feature/x", "commit_sha": SHA_B, "gated": False}
    assert not (tmp_path / "intelligence").exists()
    monkeypatch.setenv(MODE, "observe")
    out = mcp_server.promote_from_github.__wrapped__("p1", "feature/x")
    assert out["learning_evidence"]["recorded"] is True


# ======================= HIGH-2: reviewer identity =======================

def test_graph_rejects_reserved_keys_before_anything_else():
    for key in ("_authenticated_reviewer_client_id", "_x"):
        with pytest.raises(ValueError, match="reserved keys"):
            G.resume_external_review(None, {}, {key: "admin", "findings": []})


def _to_review(env, pid):
    g, base = env
    _seed(base, pid)
    _, cfg = G.start_run(g, project_id=pid, run_number=1, base_dir=base, task_spec_id="task-1")
    sha = _build(g.get_state(cfg).values["worktree_path"])
    G.resume_run(g, cfg, _sub(sha))
    assert g.get_state(cfg).next == ("await_external_review",)
    return g, cfg, base, sha


def _rows(base):
    items = le.query_candidates(base)["items"]
    return items, [FIESStore(base).get_milestone_receipt(i["receipt_id"]) for i in items]


def test_graph_binds_authenticated_client_only_from_parameter(env, monkeypatch):
    monkeypatch.setenv(MODE, "observe")
    g, cfg, base, sha = _to_review(env, "bindp")
    with pytest.raises(ValueError, match="reserved keys"):
        G.resume_external_review(g, cfg, {**_rev(sha, [True, True]), "_authenticated_reviewer_client_id": "forged"})
    assert g.get_state(cfg).next == ("await_external_review",)
    G.resume_external_review(g, cfg, _rev(sha, [True, True]), authenticated_client="token-client-1")
    st = g.get_state(cfg).values
    assert st["external_review_receipt"]["_authenticated_reviewer_client_id"] == "token-client-1"
    items, receipts = _rows(base)
    assert items[0]["independent_review"] == "verified"
    assert receipts[0]["evaluator"]["identity"] == "token-client-1"


def test_unauthenticated_receipt_is_pending_and_grounded_findings_never_independent(env, monkeypatch):
    monkeypatch.setenv(MODE, "observe")
    monkeypatch.setenv(BUDGET, "5")
    g, cfg, base, sha = _to_review(env, "pendp")
    G.resume_external_review(g, cfg, _rev(sha, [True, False]))  # no authenticated client
    assert "_authenticated_reviewer_client_id" not in g.get_state(cfg).values["external_review_receipt"]
    items, receipts = _rows(base)
    assert items[0]["independent_review"] == "pending"
    assert items[0]["status"] != "candidate_eligible"


def test_authenticated_failing_review_findings_still_not_independently_attributed(env, monkeypatch):
    monkeypatch.setenv(MODE, "observe")
    monkeypatch.setenv(BUDGET, "5")
    g, cfg, base, sha = _to_review(env, "authfail")
    G.resume_external_review(g, cfg, _rev(sha, [True, False]), authenticated_client="rev-B")
    items, receipts = _rows(base)
    assert items[0]["status"] != "candidate_eligible"
    for r in receipts:
        for f in r["grounded_findings"]:
            assert f["independently_attributed"] is False and f["source"] == "internal-evaluation"


@pytest.mark.parametrize("strict", [True, False])
def test_mcp_submit_external_review_rejects_forged_identity(env, monkeypatch, strict):
    g, cfg, base, sha = _to_review(env, "forgep" + ("s" if strict else "n"))
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict" if strict else "observe")
    monkeypatch.setattr(mcp_server, "_get_run_graph", lambda: g)
    monkeypatch.setattr(mcp_server, "_run_config", lambda p, n: cfg)
    monkeypatch.setattr(mcp_server, "require_role", lambda role: "rev-B" if strict else None)
    forged = {**_rev(sha, [True, True]), "_authenticated_reviewer_client_id": "admin"}
    with pytest.raises(ValueError, match="reserved keys"):
        mcp_server.run_submit_external_review.__wrapped__("x", 1, forged)
    assert g.get_state(cfg).next == ("await_external_review",)
    if strict:
        out = mcp_server.run_submit_external_review.__wrapped__("x", 1, _rev(sha, [True, True]))
        assert out["phase"] == "finished"
        assert g.get_state(cfg).values["external_review_receipt"]["_authenticated_reviewer_client_id"] == "rev-B"


def test_attach_tool_rejects_unauthenticated_and_uses_authenticated_identity(monkeypatch, tmp_path):
    monkeypatch.setenv(MODE, "observe")
    monkeypatch.setenv(BUDGET, "1")
    monkeypatch.setattr(mcp_server, "BASE_DIR", tmp_path)
    item = receipt()
    le.record_receipt(tmp_path, item, selected_mode="observe")
    fn = mcp_server.real_project_learning_attach_findings.__wrapped__
    monkeypatch.setattr(mcp_server, "require_role", lambda role: None)
    with pytest.raises(ValueError, match="REVIEWER_AUTH_REQUIRED"):
        fn(item["receipt_id"], SHA_B, [finding()])
    assert counts(tmp_path)["learning_findings"] == 0
    monkeypatch.setattr(mcp_server, "require_role", lambda role: "reviewer-7" if role == "factory-reviewer" else None)
    out = fn(item["receipt_id"], SHA_B, [finding(reviewer_client_id="evil")])
    assert out["status"] == "candidate_eligible" and out["experiment_launch"] == "not_authorized"
    assert FIESStore(tmp_path).list_learning_findings(item["receipt_id"])[0]["reviewer_client_id"] == "reviewer-7"


def _token(*scopes):
    return SimpleNamespace(scopes=list(scopes), client_id="client-1")


def test_attach_tool_role_scoping(monkeypatch):
    import mcp.server.auth.middleware.auth_context as ctx
    tool = "real_project_learning_attach_findings"
    assert tool in mcp_roles.REVIEWER_ALLOWED_TOOLS
    monkeypatch.setattr(ctx, "get_access_token", lambda: _token("factory-builder"))
    with pytest.raises(RuntimeGuardViolation, match="BUILDER_SCOPE_DENIED"):
        mcp_roles.authorize_tool(tool)
    monkeypatch.setattr(ctx, "get_access_token", lambda: _token("factory-reviewer"))
    mcp_roles.authorize_tool(tool)  # allowed
    monkeypatch.setattr(ctx, "get_access_token", lambda: None)
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    with pytest.raises(RuntimeGuardViolation, match="STRICT_AUTH_REQUIRED"):
        mcp_roles.authorize_tool(tool)


# ======================= HIGH-3: replay deduplication =======================

def test_timestamp_and_budget_shifted_retries_are_duplicates(tmp_path):
    first = le.record_receipt(tmp_path, receipt(created_at="2026-11-13T00:00:00Z", experiment_budget=0), selected_mode="observe")
    second = le.record_receipt(tmp_path, receipt(created_at="2030-01-01T09:00:00+07:00", experiment_budget=9), selected_mode="observe")
    third = le.record_receipt(tmp_path, receipt(created_at="garbage"), selected_mode="observe")
    assert first["duplicate"] is False and second["duplicate"] is True and third["duplicate"] is True
    assert {first["receipt_id"], second["receipt_id"], third["receipt_id"]} == {first["receipt_id"]}
    assert counts(tmp_path)["milestone_receipts"] == 1 and counts(tmp_path)["learning_decisions"] == 1
    stored = FIESStore(tmp_path).get_milestone_receipt(first["receipt_id"])
    assert stored["created_at"] == "2026-11-13T00:00:00+00:00" and stored["experiment_budget"] == 0  # FIRST row kept


def test_created_at_is_normalized_to_utc():
    assert receipt(created_at="2026-11-13T07:00:00+07:00")["created_at"] == "2026-11-13T00:00:00+00:00"
    assert receipt(created_at="2026-11-13T00:00:00")["created_at"] == "2026-11-13T00:00:00+00:00"
    assert receipt(created_at=None)["created_at"].endswith("+00:00")


def test_conflicting_stable_payload_is_a_conflict(tmp_path):
    le.record_receipt(tmp_path, receipt(), selected_mode="observe")
    with pytest.raises(le.EvidenceConflict, match="conflict"):
        le.record_receipt(tmp_path, receipt(verification="fail"), selected_mode="observe")
    assert counts(tmp_path)["milestone_receipts"] == 1


def test_refused_and_promoted_of_same_head_are_distinct(tmp_path):
    a = le.record_receipt(tmp_path, receipt(milestone_kind="gated_promotion"), selected_mode="observe")
    b = le.record_receipt(tmp_path, receipt(milestone_kind="gated_promotion_rejected", verification="fail"), selected_mode="observe")
    assert a["receipt_id"] != b["receipt_id"]
    assert counts(tmp_path)["milestone_receipts"] == 2


def test_concurrent_threads_produce_one_receipt_and_one_decision(tmp_path):
    FIESStore(tmp_path)
    results, errors = [], []

    def work(i):
        try:
            results.append(le.record_receipt(
                tmp_path, receipt(created_at=f"2026-11-13T00:00:{i:02d}+00:00", experiment_budget=i), selected_mode="observe"))
        except Exception as exc:  # noqa
            errors.append(exc)
    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert len({r["receipt_id"] for r in results}) == 1 and sum(not r["duplicate"] for r in results) == 1
    assert counts(tmp_path)["milestone_receipts"] == 1 and counts(tmp_path)["learning_decisions"] == 1


def _proc_worker(base, i, q):
    try:
        out = le.record_receipt(base, receipt(created_at=f"2026-11-13T00:01:{i:02d}+00:00", experiment_budget=i), selected_mode="observe")
        q.put(("ok", out["receipt_id"], out["duplicate"]))
    except Exception as exc:  # noqa
        q.put(("err", repr(exc), None))


def test_concurrent_processes_produce_one_receipt_and_one_decision(tmp_path):
    FIESStore(tmp_path)
    ctx = multiprocessing.get_context("fork")
    q = ctx.Queue()
    procs = [ctx.Process(target=_proc_worker, args=(tmp_path, i, q)) for i in range(4)]
    [p.start() for p in procs]
    out = [q.get(timeout=120) for _ in procs]
    [p.join(timeout=60) for p in procs]
    assert all(o[0] == "ok" for o in out), out
    assert len({o[1] for o in out}) == 1 and sum(1 for o in out if o[2] is False) == 1
    assert counts(tmp_path)["milestone_receipts"] == 1 and counts(tmp_path)["learning_decisions"] == 1
    assert len(le.query_candidates(tmp_path)["items"]) == 1


def test_receipt_and_decision_are_atomic(tmp_path, monkeypatch):
    FIESStore(tmp_path)

    def broken(self, c, decision):
        raise RuntimeError("injected decision failure")
    monkeypatch.setattr(FIESStore, "_insert_decision", broken)
    with pytest.raises(RuntimeError, match="injected"):
        le.record_receipt(tmp_path, receipt(), selected_mode="observe")
    assert counts(tmp_path)["milestone_receipts"] == 0 and counts(tmp_path)["learning_decisions"] == 0
    monkeypatch.undo()
    assert le.record_receipt(tmp_path, receipt(), selected_mode="observe")["recorded"] is True


def test_query_returns_only_newest_decision_per_receipt(tmp_path, monkeypatch):
    monkeypatch.setenv(BUDGET, "1")
    item = receipt()
    first = le.record_receipt(tmp_path, item, selected_mode="observe")
    assert first["status"] == "not_eligible"
    att = le.attach_findings(tmp_path, receipt_id=item["receipt_id"], reviewer_client_id="rev-1",
                             reviewed_head_sha=SHA_B, findings=[finding()], selected_mode="observe")
    assert counts(tmp_path)["learning_decisions"] == 2
    items = le.query_candidates(tmp_path)["items"]
    assert [i["status"] for i in items] == ["candidate_eligible"] and items[0]["decision_id"] == att["decision_id"]
    assert le.query_candidates(tmp_path, status="not_eligible")["items"] == []


def test_pagination_cursor_survives_superseded_decision(tmp_path, monkeypatch):
    monkeypatch.setenv(BUDGET, "1")
    items = []
    for i, ch in enumerate("cde"):
        r = receipt(source_id=f"s{i}", head_sha=ch * 40, created_at=f"2026-11-13T00:00:0{i}+00:00")
        le.record_receipt(tmp_path, r, selected_mode="observe")
        items.append(r)
    page1 = le.query_candidates(tmp_path, limit=1)
    assert page1["items"][0]["source_id"] == "s2" and page1["next_cursor"]
    le.attach_findings(tmp_path, receipt_id=items[2]["receipt_id"], reviewer_client_id="rev-1",
                       reviewed_head_sha="e" * 40, findings=[finding()], selected_mode="observe")
    page2 = le.query_candidates(tmp_path, limit=5, cursor=page1["next_cursor"])
    assert [i["source_id"] for i in page2["items"]] == ["s1", "s0"] and page2["next_cursor"] is None
    with pytest.raises(ValueError, match="cursor"):
        le.query_candidates(tmp_path, cursor="ld-unknown")


@pytest.mark.parametrize("bad", [True, "5", 0, 201, -1, 2.0])
def test_limit_validation(tmp_path, bad):
    with pytest.raises(ValueError, match="limit"):
        le.query_candidates(tmp_path, limit=bad)
    with pytest.raises(ValueError, match="limit"):
        FIESStore(tmp_path).list_learning_candidates(limit=bad)


def test_store_validates_status(tmp_path):
    with pytest.raises(ValueError, match="status"):
        FIESStore(tmp_path).list_learning_candidates(status="bogus")


_MASTER_DDL = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE milestone_receipts (
  receipt_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
  project_id TEXT NOT NULL, source_kind TEXT NOT NULL,
  source_id TEXT NOT NULL, head_sha TEXT NOT NULL,
  payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE TABLE learning_decisions (
  decision_id TEXT PRIMARY KEY, replay_key TEXT NOT NULL UNIQUE,
  receipt_id TEXT NOT NULL, status TEXT NOT NULL,
  reason TEXT NOT NULL, policy_hash TEXT NOT NULL,
  payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
  FOREIGN KEY(receipt_id) REFERENCES milestone_receipts(receipt_id));
"""


def test_additive_migration_from_master_schema_with_existing_rows(tmp_path):
    root = tmp_path / "intelligence"
    root.mkdir()
    db = sqlite3.connect(root / "fies.sqlite3")
    db.executescript(_MASTER_DDL)
    old = receipt(source_id="legacy")
    body = canonical_json(old)
    db.execute("INSERT INTO milestone_receipts VALUES(?,?,?,?,?,?,?,?,?,?)",
               (old["receipt_id"], "legacy-key", old["project_id"], old["source_kind"], old["source_id"], old["head_sha"],
                body, sha256_text(body), old["created_at"], "2026-11-13T00:00:01+00:00"))
    dec = {"decision_id": "ld-legacy", "receipt_id": old["receipt_id"], "status": "not_eligible", "reason": "legacy",
           "policy_version": "real-project-learning-v1", "policy_hash": "0" * 64, "created_at": old["created_at"],
           "handoff": {"launch_authorized": False, "production_playbook_promotion": False}}
    dbody = canonical_json(dec)
    db.execute("INSERT INTO learning_decisions VALUES(?,?,?,?,?,?,?,?,?,?)",
               ("ld-legacy", "legacy-replay", old["receipt_id"], "not_eligible", "legacy", "0" * 64, dbody,
                sha256_text(dbody), old["created_at"], "2026-11-13T00:00:02+00:00"))
    db.commit()
    db.close()
    store = FIESStore(tmp_path)
    c = store.summary()["counts"]
    assert c["milestone_receipts"] == 1 and c["learning_decisions"] == 1 and c["learning_findings"] == 0
    legacy = le.query_candidates(tmp_path)["items"]
    assert legacy[0]["decision_id"] == "ld-legacy" and legacy[0]["independent_gap_count"] == 0 and legacy[0]["findings"] == []
    # a new receipt coexists; reopening is idempotent
    assert le.record_receipt(tmp_path, receipt(source_id="new"), selected_mode="observe")["recorded"] is True
    FIESStore(tmp_path)
    assert FIESStore(tmp_path).summary()["counts"]["milestone_receipts"] == 2


# ======================= Gap: independently reviewed path =======================

def test_verified_receipt_alone_is_not_eligible(tmp_path, monkeypatch):
    monkeypatch.setenv(BUDGET, "5")
    out = le.record_receipt(tmp_path, receipt(), selected_mode="observe")
    assert out["status"] == "not_eligible"


def test_attach_with_matching_head_makes_candidate_eligible(tmp_path, monkeypatch):
    monkeypatch.setenv(BUDGET, "1")
    item = receipt()
    le.record_receipt(tmp_path, item, selected_mode="observe")
    out = le.attach_findings(tmp_path, receipt_id=item["receipt_id"], reviewer_client_id="rev-1",
                             reviewed_head_sha=SHA_B, findings=[finding()], selected_mode="observe")
    assert out["status"] == "candidate_eligible" and out["duplicate"] is False
    assert out["experiment_launch"] == "not_authorized" and out["finding_ids"][0].startswith("lf-")
    row = le.query_candidates(tmp_path)["items"][0]
    assert row["independent_gap_count"] == 1
    assert row["findings"] == [{"finding_id": out["finding_ids"][0], "kind": "verified_defect",
                                "evidence_ref": "review:defect-1", "reviewer_client_id": "rev-1", "summary": "a defect"}]
    assert row["handoff"]["launch_authorized"] is False and row["handoff"]["production_playbook_promotion"] is False
    again = le.attach_findings(tmp_path, receipt_id=item["receipt_id"], reviewer_client_id="rev-1",
                               reviewed_head_sha=SHA_B, findings=[finding()], selected_mode="observe")
    assert again["duplicate"] is True and again["finding_ids"] == out["finding_ids"]
    assert counts(tmp_path)["learning_findings"] == 1 and counts(tmp_path)["learning_decisions"] == 2
    with pytest.raises(le.EvidenceConflict):
        le.attach_findings(tmp_path, receipt_id=item["receipt_id"], reviewer_client_id="rev-1",
                           reviewed_head_sha=SHA_B, findings=[finding(summary="changed")], selected_mode="observe")


def test_zero_trusted_budget_blocks_and_receipt_budget_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv(BUDGET, "0")
    item = receipt(experiment_budget=50)  # receipt field is provenance only
    le.record_receipt(tmp_path, item, selected_mode="observe")
    out = le.attach_findings(tmp_path, receipt_id=item["receipt_id"], reviewer_client_id="rev-1",
                             reviewed_head_sha=SHA_B, findings=[finding()], selected_mode="observe")
    assert out["status"] == "not_eligible"
    row = le.query_candidates(tmp_path)["items"][0]
    assert "trusted experimental budget is zero" in row["reason"] and row["independent_gap_count"] == 1


def test_trusted_budget_parsing(monkeypatch):
    for raw, want in (("7", 7), ("500", 100), ("-3", 0), ("abc", 0), ("", 0)):
        monkeypatch.setenv(BUDGET, raw)
        assert le.trusted_budget() == want
    monkeypatch.delenv(BUDGET)
    assert le.trusted_budget() == 0


def test_attach_rejections(tmp_path, monkeypatch):
    monkeypatch.setenv(BUDGET, "1")
    good = receipt()
    bad = receipt(source_id="failed", verification="fail", head_sha="c" * 40)
    le.record_receipt(tmp_path, good, selected_mode="observe")
    le.record_receipt(tmp_path, bad, selected_mode="observe")

    def attach(**kw):
        args = dict(receipt_id=good["receipt_id"], reviewer_client_id="rev-1", reviewed_head_sha=SHA_B,
                    findings=[finding()], selected_mode="observe")
        args.update(kw)
        return le.attach_findings(tmp_path, **args)
    with pytest.raises(ValueError, match="head_sha"):
        attach(reviewed_head_sha="d" * 40)
    with pytest.raises(ValueError, match="verified"):
        attach(receipt_id=bad["receipt_id"], reviewed_head_sha="c" * 40)
    with pytest.raises(ValueError, match="unknown"):
        attach(receipt_id="mr-" + "0" * 32)
    with pytest.raises(ValueError, match="malformed"):
        attach(receipt_id="x")
    for reviewer in ("", "   ", None, "bad id with spaces"):
        with pytest.raises(ValueError):
            attach(reviewer_client_id=reviewer)
    for findings in ([], None, "x", [finding()] * 21, [123], [finding(kind="nope")],
                     [finding(evidence_ref="test:x")], [finding(evidence_ref="file:/etc/passwd")],
                     [finding(evidence_ref="review:../x")], [finding(evidence_ref="review:a b")],
                     [finding(summary="token=abc123")], [finding(summary="x" * 301)]):
        with pytest.raises(ValueError):
            attach(findings=findings)
    assert counts(tmp_path)["learning_findings"] == 0


def test_caller_supplied_independence_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv(BUDGET, "1")
    # receipt-level unattributed finding stays awaiting regardless of caller-claimed flags
    claimed = receipt(source_id="claimed", independent_review="verified",
                      evaluator={"identity": "someone", "evidence_ref": "review:x"},
                      grounded_findings=[{**finding(), "source": "me", "independently_attributed": False}])
    assert le.record_receipt(tmp_path, claimed, selected_mode="observe")["status"] == "awaiting_independent_review"
    item = receipt()
    le.record_receipt(tmp_path, item, selected_mode="observe")
    le.attach_findings(tmp_path, receipt_id=item["receipt_id"], reviewer_client_id="server-auth",
                       reviewed_head_sha=SHA_B, selected_mode="observe",
                       findings=[finding(reviewer_client_id="forged", independently_attributed=True, source="x")])
    stored = FIESStore(tmp_path).list_learning_findings(item["receipt_id"])
    assert [f["reviewer_client_id"] for f in stored] == ["server-auth"]


def test_disabled_attach_writes_nothing_and_creates_no_db(tmp_path, monkeypatch):
    monkeypatch.delenv(MODE, raising=False)
    out = le.attach_findings(tmp_path, receipt_id="whatever", reviewer_client_id="", reviewed_head_sha="x", findings=None)
    assert out == {"mode": "disabled", "status": "disabled", "recorded": False}
    assert not (tmp_path / "intelligence").exists()
    assert le.capture_if_enabled(tmp_path, project_id="p") is None


def test_policy_v2_and_hash():
    assert le.ELIGIBILITY_POLICY["version"] == "real-project-learning-v2"
    assert le.POLICY_HASH == sha256_text(canonical_json(le.ELIGIBILITY_POLICY))
    d = le.decide_eligibility(receipt(), budget=1)
    assert d["budget_used"] == 1 and d["attached_finding_ids"] == [] and d["independent_gap_count"] == 0
    assert d["findings_digest"] == sha256_text(canonical_json([]))


def test_no_forbidden_imports_in_learning_evidence():
    tree = ast.parse(Path(le.__file__).read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(("." * node.level) + (node.module or ""))
            imported |= {a.name for a in node.names}
    joined = " ".join(sorted(imported))
    for banned in ("subprocess", "quality_graph", "principal_evolution", "socket", "urllib", "requests", "http"):
        assert banned not in joined
    assert not any(isinstance(n, ast.Attribute) and n.attr in {"system", "Popen", "run"} and
                   getattr(n.value, "id", "") in {"os", "subprocess"} for n in ast.walk(tree))


# ======================= Hardening =======================

@pytest.mark.parametrize("text", [
    "password: x", "token: x", "secret=x", "secret: x", "Bearer abc", "ghp_" + "a" * 20, "github_pat_abc",
    "AKIA" + "A" * 16, "-----BEGIN KEY", "https://user:pw@host/x", "eyJhbGciOi.payload.sig",
])
def test_secret_screen(text):
    assert le.SECRET_RE.search(text)
    if " " not in text:  # refs cannot contain spaces anyway; summaries are the screened path
        with pytest.raises(ValueError):
            receipt(test_evidence_refs=["test:" + text])
    with pytest.raises(ValueError, match="secret"):
        receipt(grounded_findings=[finding(summary=text)])


def test_safe_ref_rules():
    for bad in ("file:/etc/passwd", "file:a/../b", "review:a\nb", "review:a b", "review:", "review:a;b", "test:" + "x" * 600):
        with pytest.raises(ValueError):
            le._safe_ref(bad, "ref")
    assert le._safe_ref("file:.outer_loop/evaluation_findings.json", "ref")
    assert le._safe_ref("sha256:" + "a" * 64, "ref")


def test_error_strings_are_short_and_path_free():
    err = le.failure_result(OSError("cannot open /home/user/.secret/db.sqlite3 for write " + "x" * 300))["error"]
    assert "/home" not in err and err.startswith("OSError") and len(err) <= 140
    assert le.failure_result(ValueError("boom"), type_only=True)["error"] == "ValueError"


# ---- round-3 corrective tests ----
def _receipt(**over):
    values = {
        "project_id": "project-1", "source_kind": "promotion", "source_id": "feature/demo:bbbbbbbbbbbb",
        "milestone_kind": "gated_promotion", "base_sha": SHA_A, "head_sha": SHA_B,
        "verification": "pass", "independent_review": "not_run",
        "test_evidence_refs": ["test:make-test"], "provenance_hashes": {"candidate": SHA_B},
        "test_outcomes": {"passed": 2, "failed": 0, "skipped": 0, "total": 2},
        "created_at": "2026-11-13T00:00:00+00:00",
    }
    values.update(over)
    return le.build_receipt(**values)


def _db(base: Path) -> Path:
    return FIESStore(base).db_path


def test_candidates_query_tolerates_partial_legacy_rows(tmp_path):
    result = le.record_receipt(tmp_path, _receipt(), selected_mode="observe")
    rid = result["receipt_id"]
    conn = sqlite3.connect(_db(tmp_path))
    conn.execute("UPDATE milestone_receipts SET payload_json=?", (json.dumps({"project_id": "project-1"}),))
    conn.execute("UPDATE learning_decisions SET payload_json=?",
                 (json.dumps({"decision_id": result["decision_id"], "receipt_id": rid}),))
    conn.commit()
    conn.close()
    items = le.query_candidates(tmp_path)["items"]
    assert len(items) == 1
    assert items[0]["receipt_id"] == rid
    assert items[0]["base_sha"] is None and items[0]["handoff"] == {}
    assert items[0]["evidence_refs"]["tests"] == []


def test_decide_eligibility_tolerates_partial_receipt():
    decision = le.decide_eligibility({"receipt_id": "mr-x"}, budget=0)
    assert decision["status"] == "not_eligible"


def _verified_receipt(tmp_path):
    return le.record_receipt(tmp_path, _receipt(), selected_mode="observe")["receipt_id"]


def _findings(start, n):
    return [{"kind": "verified_defect", "evidence_ref": f"review:d-{i}", "summary": "s"}
            for i in range(start, start + n)]


def test_attach_findings_cap_50_counts_existing(tmp_path):
    rid = _verified_receipt(tmp_path)
    kw = dict(receipt_id=rid, reviewer_client_id="rev-1", reviewed_head_sha=SHA_B, selected_mode="observe")
    for start in (0, 20):
        le.attach_findings(tmp_path, findings=_findings(start, 20), **kw)
    le.attach_findings(tmp_path, findings=_findings(40, 10), **kw)  # exactly 50
    with pytest.raises(ValueError, match="at most 50"):
        le.attach_findings(tmp_path, findings=_findings(50, 1), **kw)
    # replay of an existing finding does not count twice
    le.attach_findings(tmp_path, findings=_findings(0, 1), **kw)
    assert len(FIESStore(tmp_path).list_learning_findings(rid)) == 50


def _escalate(monkeypatch, tmp_path, state):
    captured = {}
    monkeypatch.setattr(nodes.git_ops, "write_and_commit_outer_loop_files", lambda *a, **k: None)
    monkeypatch.setattr(nodes, "_rails_finish", lambda *a, **k: None)
    monkeypatch.setattr(nodes, "_capture_run_learning",
                        lambda st, bd, verification: captured.setdefault("v", verification) and None)
    state = {"worktree_path": str(tmp_path), **state}
    nodes.escalate(state, {"configurable": {"base_dir": str(tmp_path)}})
    return captured["v"]


def test_escalate_verification_semantics(monkeypatch, tmp_path):
    assert _escalate(monkeypatch, tmp_path, {"evaluation_findings": [{"pass": True}]}) == "unknown"
    monkeypatch.undo()
    assert _escalate(monkeypatch, tmp_path, {"evaluation_findings": [{"pass": True}, {"pass": False}]}) == "fail"
    monkeypatch.undo()
    assert _escalate(monkeypatch, tmp_path, {"precondition_status": "failed"}) == "fail"


def test_reviewer_label_sanitized_and_capture_succeeds(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace" / "p1"
    workspace.mkdir(parents=True)
    monkeypatch.setenv("OUTER_LOOP_REAL_PROJECT_LEARNING_MODE", "observe")
    monkeypatch.setattr(nodes.git_ops, "run_git", lambda *a, **k: SHA_A)
    state = {
        "project_id": "p1", "run_number": 1, "workspace_path": str(workspace),
        "submission": {"commit_sha": SHA_B},
        "external_review_receipt": {"reviewer_actor": "Bad Label / with spaces!", "review_evidence_ref": "x"},
    }
    result = nodes._capture_run_learning(state, tmp_path, verification="pass")
    assert result["recorded"] is True
    assert nodes._sanitize_reviewer_label("a b/c") == "a_b_c"
    assert nodes._sanitize_reviewer_label("") == "unverified-reviewer"
    assert nodes._sanitize_reviewer_label(None) == "unverified-reviewer"
    assert len(nodes._sanitize_reviewer_label("x" * 200)) == 80
    row = FIESStore(tmp_path).get_milestone_receipt(result["receipt_id"])
    assert row["independent_review"] == "pending"


def _insert_v1(base: Path, **over):
    """Hand-build a receipt exactly as master (v1 key, v1 payload) would store it."""
    new = _receipt(**over)
    key = le.sha256_text("milestone-v1:" + le.canonical_json(
        {k: new[k] for k in ("project_id", "source_kind", "source_id", "head_sha")}))
    payload = {k: v for k, v in new.items() if k not in ("receipt_id", "idempotency_key")}
    payload.update({"receipt_id": "mr-" + key[:32], "idempotency_key": key})
    legacy_digest = le.sha256_text(le.canonical_json(payload))  # v1 hashed the whole payload
    store = FIESStore(base)
    with store._txn() as c:
        c.execute(
            """INSERT INTO milestone_receipts
               (receipt_id,idempotency_key,project_id,source_kind,source_id,head_sha,
                payload_json,payload_sha256,created_at,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (payload["receipt_id"], key, payload["project_id"], payload["source_kind"], payload["source_id"],
             payload["head_sha"], le.canonical_json(payload), legacy_digest, payload["created_at"], "2026-11-12T00:00:00+00:00"))
        dec = le.decide_eligibility(payload, budget=0)
        store._insert_decision(c, dec)
    return payload["receipt_id"], dec["decision_id"]


def _counts(base):
    return FIESStore(base).summary()["counts"]


def test_v1_receipt_dedupes_same_milestone_under_v2(tmp_path):
    old_id, old_dec = _insert_v1(tmp_path)
    before = _counts(tmp_path)
    result = le.record_receipt(tmp_path, _receipt(created_at="2026-11-14T09:00:00+00:00"), selected_mode="observe")
    assert result["duplicate"] is True
    assert result["receipt_id"] == old_id and result["decision_id"] == old_dec
    assert _counts(tmp_path) == before


def test_v1_receipt_with_different_milestone_kind_inserts_new(tmp_path):
    old_id, _ = _insert_v1(tmp_path)
    result = le.record_receipt(tmp_path, _receipt(milestone_kind="other_milestone"), selected_mode="observe")
    assert result["duplicate"] is False
    assert result["receipt_id"] != old_id
    assert _counts(tmp_path)["milestone_receipts"] == 2
