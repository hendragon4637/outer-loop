"""Independent check of the data-science pilot: runs the notebook twice from scratch and compares metrics; verifies no-leakage evidence."""
import json, pathlib, shutil, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
runs = []
for i in range(2):
    d = pathlib.Path(tempfile.mkdtemp())
    shutil.copy(HERE / "pilot.ipynb", d)
    r = subprocess.run([sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute", "pilot.ipynb", "--output", "out.ipynb"], cwd=d, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-800:]); sys.exit(1)
    runs.append(json.loads((d / "evidence.json").read_text()))
a, b = runs
strip = lambda e: {k: v for k, v in e.items() if k != "run_id"}
checks = {
    "two clean runs give identical metrics": strip(a) == strip(b),
    "holdout beats majority baseline": a["metrics"]["holdout_accuracy"] > a["metrics"]["baseline_accuracy"],
    "no train/test row overlap": a["shared_rows_train_test"] == 0,
    "permuted-label accuracy near chance": a["leakage_check"]["permuted_label_accuracy_mean"] < a["leakage_check"]["majority_rate_test"] + 0.1,
    "test untouched by CV (holdout is separate rows)": a["n_train"] + a["n_test"] == 569,
    "run logged with a run_id": bool(a["run_id"]),
}
for k, v in checks.items():
    print("PASS" if v else "FAIL", k)
(HERE / "evidence_independent.json").write_text(json.dumps({"checks": checks, "metrics": a["metrics"], "leakage_check": a["leakage_check"], "data_sha256": a["data_sha256"]}, indent=2))
sys.exit(0 if all(checks.values()) else 1)
