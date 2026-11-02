"""Builds pilot.ipynb. Run: python build_notebook.py  (then: jupyter nbconvert --to notebook --execute pilot.ipynb)"""
import nbformat as nbf

nb = nbf.v4.new_notebook()
C = lambda s: nbf.v4.new_code_cell(s.strip("\n"))
M = lambda s: nbf.v4.new_markdown_cell(s.strip("\n"))
nb.cells = [
M("""# Tier 1 data-science pilot: breast-cancer diagnostic classifier

**Data**: Wisconsin Diagnostic Breast Cancer, shipped with scikit-learn (`load_breast_cancer`), originally the UCI ML Repository (Wolberg, Street, Mangasarian), licensed CC BY 4.0. 569 rows, 30 numeric features, binary target.
**Goal of the pilot**: show a reproducible, leakage-free workflow with a holdout set and a tracked run, not to build a clinical model. Nothing here is medical advice."""),
C("""
import json, hashlib, os, platform, sys
import numpy as np, pandas as pd, sklearn, mlflow
from sklearn.datasets import load_breast_cancer
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score, average_precision_score, brier_score_loss
from sklearn.model_selection import train_test_split, cross_val_score, StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

SEED = 42
data = load_breast_cancer(as_frame=True)
X, y = data.data, data.target
print(X.shape, y.value_counts().to_dict(), "sklearn", sklearn.__version__)
data_sha = hashlib.sha256(pd.util.hash_pandas_object(X, index=True).values.tobytes() + y.values.tobytes()).hexdigest()
print("data fingerprint", data_sha[:16])
"""),
M("## 1. Split first, before any fitting (no leakage by construction)\nA stratified 25% holdout is carved off once. Every transformation (scaling) lives inside a `Pipeline` that is fitted on training data only."),
C("""
X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.25, stratify=y, random_state=SEED)
overlap = pd.merge(X_tr.round(8).reset_index(drop=True), X_te.round(8).reset_index(drop=True), how="inner").shape[0]
print("train", X_tr.shape, "test", X_te.shape, "| identical rows shared by train and test:", overlap)
assert overlap == 0 and set(X_tr.index).isdisjoint(X_te.index)
"""),
M("## 2. Baseline, model, cross-validation on the training set only"),
C("""
cv = StratifiedKFold(5, shuffle=True, random_state=SEED)
base = DummyClassifier(strategy="most_frequent").fit(X_tr, y_tr)
model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, random_state=SEED))
cv_acc = cross_val_score(model, X_tr, y_tr, cv=cv, scoring="accuracy")
cv_auc = cross_val_score(model, X_tr, y_tr, cv=cv, scoring="roc_auc")
print("CV (train only) accuracy %.4f +/- %.4f | AUC %.4f" % (cv_acc.mean(), cv_acc.std(), cv_auc.mean()))
"""),
M("## 3. Holdout evaluation (used once)"),
C("""
model.fit(X_tr, y_tr)
p = model.predict_proba(X_te)[:, 1]
m = {
  "baseline_accuracy": accuracy_score(y_te, base.predict(X_te)),
  "holdout_accuracy": accuracy_score(y_te, (p >= .5).astype(int)),
  "holdout_roc_auc": roc_auc_score(y_te, p),
  "holdout_pr_auc": average_precision_score(y_te, p),
  "holdout_brier": brier_score_loss(y_te, p),
  "cv_accuracy_mean": cv_acc.mean(), "cv_auc_mean": cv_auc.mean(),
}
m = {k: round(float(v), 6) for k, v in m.items()}
print(json.dumps(m, indent=2))
assert m["holdout_accuracy"] > m["baseline_accuracy"]
"""),
M("## 4. Leakage check: permutation of training labels\nIf the pipeline leaked test information, a model trained on shuffled labels would still score above chance on the untouched test set. It should not."),
C("""
rng = np.random.default_rng(SEED)
perm_acc = []
for _ in range(30):
    y_shuf = pd.Series(rng.permutation(y_tr.values), index=y_tr.index)
    perm_acc.append(accuracy_score(y_te, make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(X_tr, y_shuf).predict(X_te)))
perm = {"permuted_label_accuracy_mean": round(float(np.mean(perm_acc)), 4), "permuted_label_accuracy_max": round(float(np.max(perm_acc)), 4),
        "majority_rate_test": round(float(max(y_te.mean(), 1 - y_te.mean())), 4)}
print(perm)
assert perm["permuted_label_accuracy_mean"] < perm["majority_rate_test"] + 0.1, "possible leakage"
"""),
M("## 5. Track the run with MLflow (local file store) and write machine-readable evidence"),
C("""
mlflow.set_tracking_uri("sqlite:///mlflow.db")
mlflow.set_experiment("tier1-ds-pilot")
with mlflow.start_run(run_name="logreg-holdout") as run:
    mlflow.log_params({"seed": SEED, "test_size": 0.25, "model": "StandardScaler+LogisticRegression", "data_fingerprint": data_sha[:16],
                       "sklearn": sklearn.__version__, "python": platform.python_version()})
    mlflow.log_metrics({k: v for k, v in m.items()})
    mlflow.log_metrics({k: v for k, v in perm.items()})
    evidence = {"metrics": m, "leakage_check": perm, "data_sha256": data_sha, "seed": SEED, "run_id": run.info.run_id,
                "n_train": len(X_tr), "n_test": len(X_te), "shared_rows_train_test": int(overlap)}
    json.dump(evidence, open("evidence.json", "w"), indent=2)
    mlflow.log_artifact("evidence.json")
print("logged run", run.info.run_id)
"""),
M("""## Limits
One dataset, one model, one split: the holdout number has real sampling noise (143 test rows). A permutation test and a no-overlap check reduce, but do not eliminate, leakage risk (e.g. patient-level duplicates are not identifiable in this dataset). Not a clinical validation."""),
]
nbf.write(nb, "pilot.ipynb")
print("wrote pilot.ipynb")
