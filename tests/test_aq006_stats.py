import importlib.util, pathlib
p = pathlib.Path(__file__).resolve().parents[1] / "tools" / "aq006" / "stats.py"
s = importlib.util.spec_from_file_location("stats6", p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)


def rows(base, a2, n=0.5):
    r = []
    for t in "WXYZ":
        for rep in (1, 2):
            r += [{"arm": "A0", "task": t, "rep": rep, "score": base}, {"arm": "A2", "task": t, "rep": rep, "score": a2}, {"arm": "N", "task": t, "rep": rep, "score": n}]
    return r


def test_supported():
    v = m.verdict(rows(0.7, 0.8))
    assert v["verdict"] == "SUPPORTED_PROVISIONAL" and v["neg_control_degrades>=0.10"]


def test_ceiling():
    assert m.verdict(rows(0.97, 1.0))["verdict"] == "INCONCLUSIVE_CEILING"


def test_not_supported():
    assert m.verdict(rows(0.8, 0.7))["verdict"] == "NOT_SUPPORTED"


def test_regression_blocks():
    r = rows(0.7, 0.8)
    for x in r:
        if x["arm"] == "A2" and x["task"] == "W":
            x["score"] = 0.4
    assert not m.verdict(r)["criteria"]["no_task_regression"]
