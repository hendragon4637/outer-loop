# Outer Loop v20.4 — Validation Report

**Baseline:** `outer-loop-v20.3-openscience-desktop-integration.zip`  
**Update:** Factory Intelligence and Evaluation System (FIES) + controlled dogfooding/self-improvement design  
**Date:** 2026-10-30

## Delivered

- `outer_loop/intelligence/store.py`: standard-library SQLite WAL event, dataset, expert-assessment, experiment, and approval store.
- Immutable JSONL dataset publication with content hashes, provenance requirements, and refusal to overwrite an existing dataset version.
- Candidate dataset drafting from captured events. Drafts are explicitly unreviewed and carry no expectations/ground truth.
- Append-only expert assessments with revision links and descriptive agreement reports. Agreement is not represented as correctness.
- Experiment records and human approval records. Approval is blocked if required checks are absent, fail, or report a regression; approval does not deploy code.
- `outer-loop fies` CLI group for status, event capture/listing, candidate export, dataset publication/listing, expert assessment, agreement reporting, experiment recording, and approval.
- Best-effort, privacy-minimized capture at project initialization, Inner Loop run start/submission, evaluation-plan submission, and user observation logging. FIES capture failure is non-fatal and visible as a warning.
- Dataset case JSON Schema and dataset-card template.
- FIES architecture, dataset lifecycle, expert agreement, dogfooding, self-improvement, security, and release governance guides.
- Seven focused FIES tests, including path-traversal protection for dataset identifiers.

## Validation results

| Check | Result |
|---|---|
| `python -m compileall -q outer_loop tests` | Passed |
| `python -m pytest -q tests/test_fies_store.py` | Passed — 7 tests |
| Dataset case JSON Schema parses with `python -m json.tool` | Passed |
| `pyproject.toml` parses with Python `tomllib` | Passed |
| FIES smoke test: SQLite event insert, summary, dataset publish, SHA-256 | Passed |
| Full existing repository test suite | Not run — this build environment lacks declared `langgraph` dependency; existing package import fails before test collection |
| CLI runtime / Typer command invocation | Not validated — same missing LangGraph runtime dependency prevents importing the application package |
| Live Ubuntu deployment, remote SSH, Open Science Desktop, provider auth | Not tested |

## Important implementation boundaries

1. FIES is a first implementation, not a complete data lake or MLOps platform.
2. Automatic capture covers selected CLI lifecycle boundaries only. It does not yet capture every LangGraph node, every tool call, every audit finding, or every promotion event.
3. Candidate-case export may include prior event payload content; inspect and redact candidates before publication. Published records require provenance and inputs, but human review and licensing/privacy review remain operational requirements.
4. The current agreement report computes reviewer decision counts and raw majority share only. It does not compute Krippendorff's alpha, confidence calibration, expertise weighting, or correctness.
5. Experiment approval is a human authorization record after declared checks pass; it does not merge, release, or deploy.
6. Dogfooding is constrained to isolated candidate work, tests/evaluations, independent audit, and explicit human release approval. No autonomous production self-modification or deployment is enabled.
7. No model fine-tuning or synthetic bulk dataset generation is enabled.

## Recommended deployment sequence

1. Install the updated repository in a staging copy of the Ubuntu factory environment.
2. Back up `$OUTER_LOOP_BASE_DIR` before enabling FIES capture.
3. Run `outer-loop fies status` and verify the database location and permissions.
4. Exercise project/run/observation commands on a non-production project and inspect FIES events for accidental content capture.
5. Export candidate cases, redact and curate them, then publish the first reviewed dataset version.
6. Establish a baseline before proposing any self-improvement change.
7. Run the first internal dogfooding mission with one bounded improvement and a human-reviewed release.

**Overall:** FIES code-level validation passed for its isolated store tests. Full integration validation remains pending installation of the project's declared runtime dependencies and testing in the target Ubuntu environment.
