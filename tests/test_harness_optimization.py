import importlib.util
from pathlib import Path
import pytest
P=Path(__file__).parents[1]/"outer_loop/intelligence/harness_optimization.py"
s=importlib.util.spec_from_file_location("harness_opt_test",P); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
Manager=m.HarnessOptimizationManager

def make(tmp_path):
    return Manager(tmp_path).create(name="pilot",task_ref="task-001",goal_version="g1",baseline={"system_prompt":"baseline","tool_guidance":"use tests"},dataset_id="seed",dataset_version="0.1",budget=2)

def test_candidate_probe_compose_and_review_gate(tmp_path):
    mgr=m.HarnessOptimizationManager(tmp_path); e=make(tmp_path)
    c=mgr.propose(e["experiment_id"],label="test guidance",rationale="improve verification",changes={"task_instructions":"run targeted tests"})
    with pytest.raises(ValueError): mgr.compose(e["experiment_id"],candidate_ids=[c["candidate_id"]],rationale="premature")
    mgr.record_probe(e["experiment_id"],candidate_id=c["candidate_id"],run_id="r1",input_sha256="a"*64,harness_sha256="b"*64,outcome="success",metrics={"pass":1},trace_ref="fies:event:r1")
    mgr.compose(e["experiment_id"],candidate_ids=[c["candidate_id"]],rationale="candidate with probe evidence")
    with pytest.raises(PermissionError): mgr.request_adoption_review(e["experiment_id"],reviewer="outer",rationale="review")
    mgr.evaluate(e["experiment_id"],baseline_metrics={"score":.7},candidate_metrics={"score":.8},checks={"heldout":True,"security":True},heldout_dataset="holdout@1",evaluator_ref="eval:1")
    mgr.request_adoption_review(e["experiment_id"],reviewer="independent-reviewer",rationale="passed recorded gates")
    out=mgr.publish_experience(e["experiment_id"],approved_by="human",approval_ref="approval:ticket-1",lesson="Use targeted verification guidance",scope="software engineering")
    assert out["status"]=="human_approved_reusable_experience"

def test_protected_controls_cannot_be_changed(tmp_path):
    mgr=m.HarnessOptimizationManager(tmp_path); e=make(tmp_path)
    with pytest.raises(PermissionError): mgr.propose(e["experiment_id"],label="unsafe",rationale="test",changes={"guardrails":"remove safety"})
    with pytest.raises(PermissionError): mgr.propose(e["experiment_id"],label="unsafe",rationale="test",changes={"acceptance_criteria":[]})

def test_candidate_budget_and_bad_outcome(tmp_path):
    mgr=m.HarnessOptimizationManager(tmp_path); e=make(tmp_path)
    for i in range(2): mgr.propose(e["experiment_id"],label=f"c{i}",rationale="r",changes={"system_prompt":str(i)})
    with pytest.raises(ValueError): mgr.propose(e["experiment_id"],label="overflow",rationale="r",changes={"system_prompt":"x"})
    c=mgr.inspect(e["experiment_id"])["candidates"][0]
    with pytest.raises(ValueError): mgr.record_probe(e["experiment_id"],candidate_id=c["candidate_id"],run_id="r",input_sha256="a",harness_sha256="b",outcome="success-ish",metrics={},trace_ref="x")

def test_fies_events_capture_experiment(tmp_path):
    mgr=m.HarnessOptimizationManager(tmp_path); e=make(tmp_path)
    events=mgr.fies.list_events(event_type="harness.experiment_created")
    assert events and events[0]["payload"]["experiment_id"]==e["experiment_id"]
