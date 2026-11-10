import pytest

from outer_loop.intelligence import quality_evidence as qe


def _view(**kw):
    v = {"viewport": {"w": 390, "h": 900}, "document": {"w": 390, "h": 2000}, "h_overflow": False, "page_scroll": {"scrolled_x": 0},
         "contrast_nodes": 0, "tiny_text_nodes": 0, "clipped_total": 0, "interactions": [], "title": "T", "headings": {"h2": 2},
         "buttons": {"first_name_dom": "Go", "first_name": "Go"}}
    v.update(kw)
    return v


def _probe(**arts):
    return {"probe_version": "0.1.0", "node": "v20", "artifacts": {k: {"sha256": "ab" * 32, "views": {"390": v}} for k, v in arts.items()}}


def test_record_is_shadow_only_and_valid():
    p = _probe(A=_view())
    r = qe.build(task_id="t", run_id="r1", role="baseline", probe=p, artifact_id="A", dataset_version="d1")
    assert qe.validate(r) == [] and r["status"] == "experimental" and r["promotion"] == "none"
    r2 = dict(r, promotion="accepted")
    assert qe.validate(r2)


def test_idempotency_key_stable_and_role_sensitive():
    p = _probe(A=_view())
    a = qe.build(task_id="t", run_id="r1", role="baseline", probe=p, artifact_id="A", dataset_version="d1")
    b = qe.build(task_id="t", run_id="r1", role="baseline", probe=p, artifact_id="A", dataset_version="d1")
    c = qe.build(task_id="t", run_id="r1", role="candidate", probe=p, artifact_id="A", dataset_version="d1")
    assert a["idempotency_key"] == b["idempotency_key"] != c["idempotency_key"]


def test_pair_improved_and_negative_control_regression():
    bad = _view(h_overflow=True, document={"w": 600, "h": 2000})
    p = _probe(B=bad, C=_view())
    b = qe.build(task_id="t", run_id="r", role="baseline", probe=p, artifact_id="B", dataset_version="d")
    c = qe.build(task_id="t", run_id="r", role="candidate", probe=p, artifact_id="C", dataset_version="d")
    assert qe.pair(b, c, p, "B", "C")["verdict"] == "improved"
    # negative control: swapping roles (candidate worse than baseline) must be a regression, never improved
    b2 = qe.build(task_id="t", run_id="r", role="baseline", probe=p, artifact_id="C", dataset_version="d")
    c2 = qe.build(task_id="t", run_id="r", role="candidate", probe=p, artifact_id="B", dataset_version="d")
    assert qe.pair(b2, c2, p, "C", "B")["verdict"] == "regression"
    with pytest.raises(ValueError):
        qe.pair(c, b, p, "C", "B")
