# Artifact Evolution Evidence Bundle

This operator tool creates a new, owner-private, offline HTML bundle from
already-recorded evidence. It is an inspection aid, not an evaluator or an
artifact runner. It does not change FIES, research records, project history, or
the public Principal dashboard.

## Sources and gaps

- `project=PATH` verifies every entry in a PrivasiSiap-style
  `evidence-report/manifest.json`. The current implementation selects one
  manifest-bound screenshot and reports `NO_BASELINE_SCREENSHOT` when there is
  no honest predecessor image.
- `research=PATH` reuses the strict sealed-history collector in
  `principal_artifact_evolution.py`. Only paired baseline/candidate files bound
  by the sealed manifests are summarized. The bundle also contains its existing
  verified source/diff viewer, generated without live previews or execution.
  Fixed-name sealed `fies.json` and `decision.json` records contribute only
  allow-listed lineage fields plus their hashes; the FIES database is never
  opened or changed.
- `experiment=FILE` checks the score delta and threshold in a small JSON
  record. A decision inconsistent with those values is rejected.

The HTML has an offline Content Security Policy, contains no scripts, executes
no artifact, and escapes imported text. Output directories are mode `0700`; all
files are `0600`. Existing output is never overwritten.

## Usage

Validate without writing:

```text
python -m outer_loop.intelligence.artifact_evolution_evidence \
  --source project=/path/to/project \
  --source research=/path/to/sealed/evolution \
  --source experiment=/path/to/experiment.json \
  --dry-run
```

Build a private bundle:

```text
python -m outer_loop.intelligence.artifact_evolution_evidence \
  --source project=/path/to/project \
  --source research=/path/to/sealed/evolution \
  --source experiment=/path/to/experiment.json \
  --output /new/private/output
```

Open `index.html` directly. Do not publish the bundle or serve it on a LAN.

## Deliberate non-capabilities

There is no database, service, scheduler, model, agent, FIES writer, promotion
action, or deployment path. A same-session review is not independent review.
Historical scores do not establish general improvement.
