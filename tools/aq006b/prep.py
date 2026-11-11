"""Device-side prep (plain python3): build v2 replay pairs from frozen AQ-006 acceptance scores. usage: prep.py SCORES_JSON ARTIFACT_DIR OUT_DIR PAIRS_IN"""
import json, sys, shutil, hashlib, pathlib
scores, art, out, pairs_in = sys.argv[1:5]
d = json.load(open(scores)); out = pathlib.Path(out); (out / "in").mkdir(parents=True, exist_ok=True)
EV = {"id": "aq006-score6", "version": "tools/aq006@f72e025a", "sha256": hashlib.sha256(open("/home/aipc/aq006run/h6/tools/aq006/score6.py", "rb").read()).hexdigest()}
def rec(k):
    v = d[k]; fg = set(v["failed_gates"])
    return {"gates": {f"G{i}": ("fail" if f"G{i}" in fg else "pass") for i in range(1, 11)}, "gates_passed": v["gates_passed"], "tasks_passed": v["checks_passed"],
            "h_overflow": "G1" in fg, "sha256": v["sha256"], "failed": v["failed_checks"] + v["failed_gates"],
            "dimensions": {dn: {"passed": p, "total": t} for dn, (p, t) in v["dims"].items()}, "evaluator": EV}
pairs = []
for p in json.load(open(pairs_in)):
    for k in (p["base"], p["cand"]): shutil.copy(f"{art}/{k}.html", out / "in" / f"{k}.html")
    pairs.append({**{x: p[x] for x in ("run", "kind", "task", "base", "cand")}, "base_rec": rec(p["base"]), "cand_rec": rec(p["cand"])})
# extra evidence-quality cases (all candidates are real frozen artifacts, but evidence is withheld/tampered)
b, c = "X1_A0_r1", "X1_A2_r1"
miss = {**rec(c), "dimensions": {}}; noev = {**rec(c), "evaluator": None}
pairs.append({"run": f"{b}__{c}__missing_dims", "kind": "insufficient_missing_dimensions", "task": "X1", "base": b, "cand": c, "base_rec": rec(b), "cand_rec": miss})
pairs.append({"run": f"{b}__{c}__no_evaluator", "kind": "insufficient_no_evaluator", "task": "X1", "base": b, "cand": c, "base_rec": rec(b), "cand_rec": noev})
# tamper: recorded hash will not match the artifact bytes the runner recomputes
pairs.append({"run": f"{b}__{c}__hash_tamper", "kind": "defective_hash_mismatch", "task": "X1", "base": b, "cand": c, "base_rec": rec(b), "cand_rec": {**rec(c), "sha256": "0" * 64}})
json.dump(pairs, open(out / "in" / "pairs.json", "w"), indent=1)
print(len(pairs))
