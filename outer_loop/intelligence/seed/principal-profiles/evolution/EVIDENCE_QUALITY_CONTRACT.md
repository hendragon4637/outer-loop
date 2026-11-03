# Evidence-quality contract (v1) between PR #33 and PR #34

Status: proposed by the Principal agent (Claude), 2026-11-03, base master `f224e14850b8d59753f316672d584f42d7d350af`.
Purpose: let two contributors work in parallel without editing each other's files. ChatGPT (PR #33) produces evidence-quality assessments. The research program controller (PR #34) consumes them. Either side can be replaced by Claude or another reviewer without changing the other.

Communication channel: GitHub only (this file, PR comments, review). No messaging server, no new orchestrator, no new MCP tool.

## 1. Record schema `principal-evidence-quality/1`

One JSON file per assessment. Immutable once committed. A correction is a new file with `supersedes` set. Never edit an old assessment.

```json
{
  "schema": "principal-evidence-quality/1",
  "assessment_id": "eq-gen-005-0001",
  "generation": "gen-005",
  "experiment_id": "11d02784-d85d-43af-bb0e-c99a78fc3a43",
  "assessed_at": "2026-11-03T10:00:00Z",
  "assessor": {"name": "ChatGPT", "role": "reviewer", "model_family": "gpt", "session": "free text"},
  "subject": {"decision_sha256": "<sha256 of the generation's decision.json bytes>", "frozen_verdict": "provisional", "frozen_action": "stop_budget", "frozen_delta": 0.0333},
  "status": "invalidated",
  "counts_as_improvement": false,
  "effective": {"verdict": "inconclusive", "delta": 0.0},
  "findings": [
    {"id": "f1", "kind": "unsuitable_test", "scenario": "D-software_engineering-01-h3", "group": "G_failure_injection",
     "test": "test_confirm_failure_keeps_the_hold_active", "description": "Rewinds the clock; the contract never allows it.", "evidence_refs": ["gen-005/frozen/hidden/hidden_d01.py"]}
  ],
  "supersedes": null,
  "sha256": "<sha256 of the canonical JSON of this record without the sha256 field>"
}
```

Rules:
- `status` is one of `valid`, `degraded`, `invalidated`. `unassessed` is not a stored status: it means no file exists.
- `invalidated` and `degraded` require `counts_as_improvement` false. Only `valid` may be true.
- `effective.verdict` and `effective.delta` are optional (null allowed). They are the later scientific reading. They never replace the frozen verdict.
- `sha256` is the SHA-256 hex of `json.dumps(record_without_sha256, sort_keys=True, separators=(",", ":"))`.
- `subject.decision_sha256` binds the assessment to the exact frozen decision it reinterprets.
- `assessor.model_family` is honest. A same-family review is allowed and is labelled as such by the controller.
- Readers ignore unknown fields. An unknown major version (`/2`) is `unreadable` and is treated like no counted improvement.

## 2. Storage

`outer_loop/intelligence/seed/principal-profiles/evolution/evidence-quality/<generation>/<assessment_id>.json`

- The latest assessment for a generation is the one no other file lists in `supersedes`.
- Two latest assessments for one generation is a conflict. The controller treats it as `unreadable` and asks for a superseding record.
- PR #33 owns this directory. PR #34 only reads it.

## 3. How the controller consumes it

Adapter: `outer_loop/intelligence/principal_program_evidence.py` (PR #34, read only). Output per generation: `status` in `valid | degraded | invalidated | unassessed | unreadable`, plus `counts_as_improvement`, `assessment_id`, `sha256`, `effective`.

Effective-evidence rules:
- A generation with a frozen verdict `provisional` or `experimental_champion` counts as improvement evidence only when status is `valid` and `counts_as_improvement` is true.
- `unassessed` and `unreadable` positive verdicts do not count and hold that domain's improvement lane until an assessment exists. Other domains are not held.
- `invalidated` or `degraded`: the generation is excluded from confirmation counts and from promotion. The lane's next objective becomes evaluator repair before any new improvement campaign.
- Negative, tie and inconclusive frozen verdicts are not held by this rule.

## 4. Invalidation behaviour

1. The original `decision.json`, `results.json`, `attestation.json` and the FIES events stay as recorded. Nothing is rewritten.
2. The controller appends a ledger entry that quotes the assessment id and sha256 it used, so the reading is reproducible later.
3. A promotion request that cites an invalidated generation is refused by the controller. (PR #33 owns the equivalent check inside the promotion gate; the two checks are independent and both must pass.)
4. The next campaign for that domain is an evaluator-repair campaign. It may propose hidden-test review changes for a new frozen generation. It may not touch protected evaluation policy; that needs a human.

## 5. File ownership

| Owner | Files |
|---|---|
| PR #33 (ChatGPT) | `evolution/evidence-quality/**`; its own module (suggested `outer_loop/intelligence/principal_evidence.py`); its own tests (`tests/test_principal_evidence*.py`); optional one additive `evidence_quality` key in `principal_dashboard_publish.enrich()` |
| PR #34 (Claude) | `outer_loop/intelligence/principal_program.py`; `outer_loop/intelligence/principal_program_evidence.py`; `tests/test_principal_program*.py`; `evolution/PROGRAM_CONTROLLER.md`; this contract file |
| Nobody edits | `principal_continuation.py` (`GOVERNANCE` and its hash), `principal_experiment.py`, `principal_evolution.py`, `evolution/gen-*/**`, `evolution/evolution.json` |
| Shared, read only | `evolution/dashboard/limitations.json` (already states the gen-005 defect in prose) |

If one side needs a change in a file it does not own, it asks in a PR comment first.

## 6. Reproducibility and backward compatibility

- No existing record changes. gen-001 to gen-005 stay `unassessed` until an assessment file is added. That is a valid state, not an error.
- The controller works with no evidence-quality directory at all.
- Reinterpretation is a new file plus a new ledger entry. Replaying the ledger always yields the same controller state.

## 7. Delay or abandonment

- PR #33 delayed: the controller runs with every generation `unassessed`. Positive-verdict lanes are held, other domains proceed. No behaviour depends on PR #33 being merged.
- PR #33 abandoned: Claude or another authorized reviewer writes assessments in this same schema. Nothing in PR #34 names ChatGPT.
- PR #34 delayed or abandoned: PR #33 stands alone. Its assessments are plain files and are useful without the controller.
- Interface change after both are open: change this file first in a PR comment on the PR that proposes it, then update both sides. The `/1` suffix changes only for a breaking change.

## 8. Not decided here

- How the promotion gate in PR #33 reads assessments. That is PR #33's design; it must not weaken `principal_continuation.promotion_gate`.
- Whether gen-005 is `invalidated` or `degraded`. That is PR #33's finding to make. The controller does not assume it.
