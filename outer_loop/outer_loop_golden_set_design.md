# Golden-Set Calibration — Design (PROPOSED)

**Status: prospective, design-only.** Nothing in this document exists in code. It builds on the `compile_evaluation_plan` / `evaluation_plan.json` proposal already documented in `outer-loop-blueprint-v4.html` §1/§2/§5 — read that first if you haven't; this document assumes `evaluation_plan.json`'s shape (`{check_id, location, method, verification_notes, script?}`, `method` one of `read-code`/`run-script`/`use-live-artifact`/`read-output-file`) as already agreed, not something this document re-argues. This is a discussion write-up, not an implementation plan — no schema below is final, no file layout below is committed to.

## Why this exists

`compile_evaluation_plan` was designed as an interrupt-shaped, heavily human-manual stage "for a start" — with the explicit property that it could graduate to fully automatic later without changing anything downstream, since `evaluate` only ever consumes the committed `evaluation_plan.json` file, never how it got produced. That graduation claim was never backed by a mechanism for actually deciding *when* it's safe. Golden-set calibration is that mechanism: a curated collection of cases where the "right answer" is already known and human-confirmed, run against the current prompts/harnesses to produce an actual agreement number, rather than a judgment call made from vibes.

The same idea applies to `evaluate` itself, not just the plan-compiling stage — both are candidates for this kind of check, and the design below treats them uniformly (see Scoring, below).

## What a golden case is

One case is a bundle, chained to a single fixed input, so that a disagreement can be attributed to exactly one stage rather than smeared across all of them. The fixed input is a specific `task_spec` (with its `acceptance_criteria`) evaluated against a specific commit of a specific artifact. Everything else in the bundle is the human-confirmed correct answer for that fixed input, at each stage:

```json
{
  "case_id": "golden-readme-quickstart-a91f3c2",
  "source": {
    "kind": "promoted_run",
    "project_id": "readme-quickstart",
    "run_number": 1,
    "commit_sha": "a91f3c2"
  },
  "task_spec": { "...": "the real TaskSpec this case is pinned to, embedded or referenced" },
  "golden_evaluation_plan": {
    "criteria": [
      {
        "check_id": "ac-1",
        "location": "README.md, first screen",
        "method": "read-output-file",
        "verification_notes": "make run just cats README.md -- check whether \"install\" appears in the first ~200 characters of that output."
      }
    ]
  },
  "golden_evaluation_result": [
    { "acceptance_criterion_id": "ac-1", "pass": true, "reason": "Install command is the first line under ## Install." }
  ],
  "status": "draft",
  "drafted_by": "llm",
  "reviewed_by": null,
  "reviewed_at": null
}
```

`source.kind` is one of `promoted_run`, `escalated_run`, or `synthetic` (a purpose-built fixture, not tied to any real project — the natural next step for `scenarios/scenario_1_readme_quickstart.py` and `scenario_2_imgshrink_cli.py`, which already have everything a golden case needs except a hand-authored `golden_evaluation_plan`). `status` is `draft` until a human reviews it; nothing with `status: draft` counts toward any reported agreement number — see Lifecycle below.

**A real design wrinkle, not glossed over:** this schema fits `promoted_run` and `synthetic` cases cleanly, but only fits *some* `escalated_run` cases. An escalation that came from a genuine failing acceptance criterion (i.e., `evaluate` ran, produced real findings, and the run correctly never promoted) maps in directly — the golden verdict is the failing finding, same as above. An escalation from `outer_loop_directory_tamper`, `spec_delta_output_invalid`, or `evaluation_output_invalid` isn't really about whether a criterion passed or failed at all — there's no meaningful "correct verdict per criterion" to encode, because the run never got a clean evaluation pass to begin with. Those escalation types are probably out of scope for this schema entirely, not just harder to encode — worth confirming before building anything that assumes all escalations are fair game.

## Lifecycle: draft → review → approve → (optional) promote

1. **Draft.** An agentic pass authors the bundle. For a synthetic case, that's authoring the whole thing from a purpose-built fixture project — plausibly even using the Evaluation-Plan Harness prompt itself, in a different mode ("author the ideal answer" instead of "investigate an ambiguous real case"). For a real run, it's re-deriving what the plan and verdict *should* look like against that run's actual final commit — effectively running `compile_evaluation_plan` and `evaluate` once more in a "propose a golden answer" mode, informed by what actually happened.
2. **Review.** A human reads the draft against their own judgment (and, for a real run, against what they remember actually happening) and corrects anything wrong — location, method, a verdict, the reasoning. Nothing skips this step; a rushed rubber-stamp here just relocates the trust problem instead of solving it.
3. **Approve.** The human marks it `status: approved`. Only from this point does it exist for scoring purposes.
4. **Promote (real-run cases only, optional).** An approved project-level case can be lifted into the shared, package-level suite via a separate, deliberate action. A case doesn't have to be promoted to be useful — it's still valid for that project's own golden set either way — but only promoted cases contribute to the cross-project, cross-domain benchmark.

## Storage: project-level curation, package-level aggregation

Project-level: `workspace/<project_id>/.outer_loop/golden/<case_id>.json` — committed the same way everything else in a project's `.outer_loop/` is, so it's git history, not a separate store. This is where a case is drafted, reviewed, and approved, close to the run it came from.

Package-level: a new top-level directory in the `outer_loop` repo itself, alongside `scenarios/` (e.g. `golden/`) — cases here are either hand-authored synthetic fixtures (the natural extension of the existing two scenarios) or promoted copies of approved project-level cases. This tier exists because the thing being calibrated is the *system's own prompts and harnesses*, not any one project's correctness, so the benchmark that actually matters for a "should we automate this" decision needs to span many projects and domains, not just one.

A promoted case references its source project/run/commit rather than assuming the package-level copy is the only place it lives — the project-level original stays in place as that project's own record.

## Scoring

Asymmetric on purpose, matching what's actually automatable today:

- **`evaluation_plan` (once `compile_evaluation_plan` exists):** strict, per criterion, on `method` only — exact match against the golden case's `method` or it counts as a disagreement. `location`/`verification_notes` are free text; comparing them automatically isn't attempted here (a softer grading pass is a plausible future extension, not part of this design).
- **`evaluation_result` (`evaluate`'s output today):** strict, per criterion, on `pass`/`fail` — the same treatment, and the more natural of the two since it's already a boolean.
- **`acceptance_criteria`:** out of scope for automated scoring. Nothing produces criteria except a human, in a Claude Desktop Project — there's no automated candidate output to compare against a golden answer yet. Revisit if elicitation itself ever becomes a target for automation.

## The runner

A new, standalone entrypoint — not routed through `calibration_graph.py` at all (see Relationship, below). Something like:

```
outer-loop golden run [--scope project:<project_id> | --scope package]
```

For each approved case in scope, it re-runs the relevant stage (`compile_evaluation_plan`'s harness, `evaluate`, or both) against that case's fixed input **in shadow mode** — producing a candidate output without writing anything into any real run's state, the same way the existing scenarios exercise the graph without being the graph's normal caller. It diffs the candidate against the golden answer per the scoring rules above, and reports:

- an aggregate agreement rate per stage (e.g. "`evaluation_plan` method: 34/36 criteria agreed across 12 cases")
- the specific cases and criteria that disagreed, with both the candidate and golden answer shown side by side, so a human can actually look at what went wrong rather than just see a number

This is the artifact you'd point to when deciding whether `await_evaluation_plan` should stop being a mandatory interrupt — re-run whenever the `compile_evaluation_plan` prompt changes, not just once.

## Relationship to what already exists

Three mechanisms now measure "is the outer loop getting it right," and they deliberately don't share machinery, because they're checking different things against different kinds of ground truth:

| Mechanism | Ground truth | Compares | Cadence |
|---|---|---|---|
| Golden-set calibration (this doc) | Curated, human-approved labels | An automated stage's candidate output vs. the golden answer, for a fixed input | Whenever prompts/harnesses change |
| Calibration Cycle (`calibration_graph.run_calibration_cycle`) | Real-world production events (`real_observations`) | `evaluation_findings` vs. what actually happened after promotion | Its own batch/time cadence |
| Observation feedback (`backlog_graph`, Observation Feedback Claude Project) | A human noticing something in production | Nothing scored — drafts a new `BacklogEntry` to fix a gap | Whenever a human logs an `Observation` |

Golden-set calibration is the only one of the three that never touches a real run's state and never requires production traffic to exist at all — a synthetic case is useful on day one of a brand-new project.

## Deliberately left open

- **Escalated-run eligibility.** Which `trigger_reason`s actually produce a usable golden case (see the wrinkle above) isn't fully worked out.
- **The graduation threshold.** No agreement rate has been proposed as "enough" to flip `await_evaluation_plan` from mandatory to optional. That's a policy call best made once this mechanism exists and has produced real numbers to look at, not decided in the abstract now.
- **Everything about actual implementation** — a `GoldenCase` pydantic model, the exact CLI surface (`golden_app` as a new `typer.Typer` sub-app, following the existing `draft_app`/`run_app`/`backlog_app`/`observation_app` pattern in `cli.py`), shadow-mode execution mechanics, where the promote-to-package-level step actually lives in code. None of that is decided here; this document is the design to react to, not a spec to build from yet.
