"""business-sim/1 experimental score policy + graph. Scratch FIES only (tmp_path); artifact-quality policies are untouched."""
import copy
import hashlib
import json

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from outer_loop import business_quality as bq
from outer_loop.intelligence import artifact_quality as aq
from outer_loop.intelligence.store import FIESStore

PID = "business-sim/1"
POL = bq.POLICIES[PID]
EV = {"id": "biz-test", "version": "1", "sha256": "0" * 64}
SEEDS = list(range(201, 217))


def arm(profits, viol=False, cash=300.0, res=100.0):
    return [{"seed": s, "profit": p, "min_cash": cash, "violations": 1 if viol else 0, "resource": res} for s, p in zip(SEEDS, profits)]


BASE = arm([1800 + (i % 4) * 20 for i in range(16)])
GOOD = arm([2000 + (i % 4) * 20 for i in range(16)])                 # about +11% on every seed
CONTROL = arm([900 + (i % 4) * 20 for i in range(16)], viol=True)     # clearly bad: -50% and violations
BAD = arm([800 + (i % 4) * 20 for i in range(16)])                    # candidate that behaves like the negative control
VIOL = arm([2000 + (i % 4) * 20 for i in range(16)], viol=True)


def ev(cand, ctl=CONTROL, base=BASE, evaluator=EV):
    return {"baseline": base, "candidate": cand, "control": ctl, "evaluator": evaluator}


def _graph(store, saver=None):
    return bq.build_business_graph(saver or MemorySaver(), store)


def _start(g, cfg, **kw):
    return g.invoke({"project_id": "p", "run_id": "biz/run-1", "artifact_ref": "abc", "scenario_sha256": "x" * 8, "policy_id": PID,
                     "policy_sha256": bq.policy_sha256(PID), **kw}, cfg)


def _run(tmp_path, cand, ctl=CONTROL, thread="t", **kw):
    store = FIESStore(tmp_path); cfg = {"configurable": {"thread_id": thread}}; g = _graph(store)
    _start(g, cfg, **kw)
    g.invoke(Command(resume={"baseline": BASE, "control": ctl, "evaluator": EV}), cfg)
    return g.invoke(Command(resume={"candidate": cand}), cfg), store


def _n(store):
    return store._connect().execute("select count(*) from events where event_type=?", (bq.EVENT_TYPE,)).fetchone()[0]


def test_1_positive_comparison_passes_provisionally_and_records(tmp_path):
    out, store = _run(tmp_path, GOOD)
    d = out["decision"]
    assert d["action"] == "pass_provisional" and d["comparison"]["ci_lower"] > 0 and d["control"]["valid"]
    assert "FR-001" in d["independent_review"]
    p = store.list_events(event_type=bq.EVENT_TYPE, limit=5)[0]["payload"]
    assert p["policy_id"] == PID and p["policy_sha256"] == bq.policy_sha256(PID) and p["evidence"]["evaluator"] == EV


def test_2_negative_control_like_candidate_is_rejected(tmp_path):
    out, _ = _run(tmp_path, BAD)
    assert out["decision"]["action"] == "reject" and out["decision"]["comparison"]["regressions"]


def test_3_constraint_violations_reject_even_with_higher_profit(tmp_path):
    out, _ = _run(tmp_path, VIOL)
    assert out["decision"]["action"] == "reject" and any("violation" in w for w in out["decision"]["comparison"]["regressions"])
    assert bq.decide_business(ev(arm([2000] * 16, cash=5.0)), POL)["action"] == "reject"


def test_4_missing_or_invalid_evidence_escalates_never_passes(tmp_path):
    assert bq.decide_business({**ev(GOOD), "control": None}, POL)["insufficient"] == ["negative control missing"]
    assert bq.decide_business(ev(GOOD[:5]), POL)["action"] == "escalate"
    bad_row = copy.deepcopy(GOOD); bad_row[0]["profit"] = float("nan")
    assert bq.decide_business(ev(bad_row), POL)["action"] == "escalate"
    assert bq.decide_business(ev(GOOD, evaluator={"id": "x"}), POL)["action"] == "escalate"
    out, _ = _run(tmp_path, GOOD[:8])  # seeds differ from the 16 baseline seeds
    assert out["decision"]["action"] == "escalate" and out["decision"]["reason"] == "insufficient_evidence"


def test_control_invalid_escalates_even_if_candidate_improves():
    d = bq.decide_business(ev(GOOD, ctl=arm([1790 + (i % 4) * 20 for i in range(16)])), POL)
    assert d["action"] == "escalate" and d["reason"] == "control_invalid"


def test_no_improvement_and_noninferior_escalate():
    d = bq.decide_business(ev(arm([1801 + (i % 4) * 20 for i in range(16)])), POL)
    assert d["action"] == "escalate" and d["reason"] in ("non_inferior_no_improvement", "no_improvement")


def test_5_checkpoint_recovery_with_fresh_graph_and_saver(tmp_path):
    db = str(tmp_path / "ck.db"); store = FIESStore(tmp_path / "f"); cfg = {"configurable": {"thread_id": "r"}}
    with SqliteSaver.from_conn_string(db) as saver:
        g = _graph(store, saver); _start(g, cfg)
        g.invoke(Command(resume={"baseline": BASE, "control": CONTROL, "evaluator": EV}), cfg)  # stops at await_candidate
    with SqliteSaver.from_conn_string(db) as saver:  # fresh graph + fresh saver connection = recovery
        g2 = _graph(store, saver)
        assert g2.get_state(cfg).next == ("await_candidate",)
        out = g2.invoke(Command(resume={"candidate": GOOD}), cfg)
    assert out["decision"]["action"] == "pass_provisional" and _n(store) == 1


def test_6_idempotent_replay_records_one_event(tmp_path):
    _run(tmp_path, GOOD, thread="a")
    _, store = _run(tmp_path, GOOD, thread="b")
    assert _n(store) == 1
    _run(tmp_path, BAD, thread="c")
    assert _n(store) == 2  # a different decision is a different event


def test_submission_cannot_set_policy_and_bad_sha_escalates(tmp_path):
    store = FIESStore(tmp_path); cfg = {"configurable": {"thread_id": "o"}}; g = _graph(store)
    _start(g, cfg); g.invoke(Command(resume={"baseline": BASE, "control": CONTROL, "evaluator": EV}), cfg)
    out = g.invoke(Command(resume={"candidate": GOOD, "policy": {"min_improvement_rel": -1}}), cfg)
    assert out["decision"]["action"] == "escalate" and "policy keys" in out["decision"]["reason"]
    out2, _ = _run(tmp_path / "s", GOOD, thread="s", policy_sha256="f" * 64)
    assert out2["decision"]["action"] == "escalate" and "sha256 mismatch" in out2["decision"]["reason"]


def test_policy_hash_stable_and_legacy_policies_untouched():
    assert bq.policy_sha256(PID) == hashlib.sha256(json.dumps({"id": PID, **POL}, sort_keys=True).encode()).hexdigest()
    assert set(aq.SCORE_POLICIES) == {"ui-behavior/1"} and aq.SCORE_CONTRACT_V2 == "artifact-quality/2" and bq.EVENT_TYPE not in aq.EVENT_TYPES
