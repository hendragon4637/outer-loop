"""
Cross-node / cross-process payload contracts for the outer loop, v2.

v1 -> v2 changes worth knowing about if you're diffing:
  - No `project_id: UUID` tied to a `projects` table. `project_id` is now
    just the directory name (str), validated against the filesystem.
  - `ArtifactSubmission` no longer carries `artifact_type`/`locator` --
    that whole problem is solved by the harness always producing a
    Makefile (run/test targets) + AGENTS.md, checked deterministically,
    not declared per-submission.
  - `SimulationFinding` (two judge types) is replaced by
    `EvaluationFinding` (one row per acceptance criterion, produced by
    whichever coding-agent SDK promptfoo's agent-rubric assertion spawned).

Since v2: `EvaluationPlanCriterion`/`EvaluationPlan` added for the
opt-in, off-by-default `compile_evaluation_plan`/`await_evaluation_plan`
stage (see graph.py, nodes.py, plan_executor.py) -- a "wiring" step that
investigates the artifact once and maps each acceptance criterion to a
concrete way to check it, so `evaluate` can route through the cheapest
sufficient mechanism instead of always spawning a full sandboxed
coding-agent harness. See outer_loop_golden_set_design.md and the
blueprint for the fuller design rationale.

Since v3: the evaluation-plan stage is ON by default now (see
graph.start_run's enable_evaluation_plan, cli.py's
--disable-evaluation-plan) -- comments elsewhere in this package that
still call it "opt-in, off by default" are describing the pre-v3
default, not the mechanism itself, which is unchanged.

Also since v3: `north_star` grows a real, structured shape
(`NorthStar`/`NorthStarItem`/`NorthStarInvariant`/
`NorthStarAcceptanceCriterion` below) instead of being one opaque string.
Both `OuterLoopState.north_star` and `BacklogDraftState.north_star` stay
typed `Any` rather than `NorthStar` on purpose: an older project's
north_star.json still has the plain-string shape, nothing here migrates
it automatically (see backlog_graph.update_north_star for the deliberate,
human-triggered way to move a project onto the new shape), and every
current reader (nodes.prepare_run, run_meta.json, etc.) already treats
`north_star` as an opaque passthrough value rather than doing string-
specific operations on it, so both shapes flow through unchanged either
way.

`EvaluationFinding.commit_sha` and `FindingReview` are also new in v3 --
see their own docstrings below. `NorthStarAuditState` is the state shape
for the new, separate, project-scoped audit graph (northstar_graph.py) --
structurally similar to BacklogDraftState (no worktree, nothing
run-scoped), not to OuterLoopState.
"""
from __future__ import annotations

from typing import Any, Literal, Optional, TypedDict

from pydantic import BaseModel, Field, model_validator


class Persona(BaseModel):
    id: str
    name: str
    role: str
    disposition: str


class AcceptanceCriterion(BaseModel):
    id: str
    persona_id: str
    statement: str
    classification: Literal["structural", "stylistic"]


class NorthStarItem(BaseModel):
    """One numbered, id'd statement inside a structured NorthStar --
    a capability (C-n), quality (Q-n), boundary (B-n), or delivery item
    (D-n). Shared shape across all four; invariants add violated_when
    (see NorthStarInvariant)."""

    id: str
    statement: str


class NorthStarInvariant(NorthStarItem):
    violated_when: str = ""


class NorthStarAcceptanceCriterion(BaseModel):
    """A north star's own acceptance criteria -- same fields as the
    task-spec AcceptanceCriterion, plus target_id linking it to exactly
    which capability/invariant/quality/boundary/delivery item it checks.
    That link is what lets a north-star audit know, for every id in
    NorthStar.capabilities/.invariants/etc, whether any criterion exists
    for it at all -- a capability with zero criteria targeting it simply
    never gets rendered into a test, rather than needing a separate
    coverage check (see the blueprint's north-star audit section).

    target_id is not cross-checked at this model's level, same as
    EvaluationPlanCriterion.check_id isn't -- northstar_graph.py is what
    looks it up, and treats a dangling target_id as a caller mistake to
    surface, not something to validate here."""

    id: str
    persona_id: str
    statement: str
    classification: Literal["structural", "stylistic"]
    target_id: str


class NorthStar(BaseModel):
    """A project's north star, structured -- see backlog_nodes.py's
    module docstring for why this is still "created once", now editable
    via backlog_graph.update_north_star (a plain write, no interrupt --
    see that function's own docstring for why).

    qualities/boundaries reuse NorthStarItem's shape rather than being
    plain strings, on purpose: a north-star acceptance criterion's
    target_id can point at any of capabilities/invariants/qualities/
    boundaries/delivery uniformly, not just the two that happen to also
    be gate-checkable (capabilities/invariants). Nothing about this
    model requires every item to have a criterion targeting it, or every
    criterion's target_id to resolve -- see NorthStarAcceptanceCriterion.

    Back-compat: an older project's north_star.json has {"north_star":
    "<str>"} instead of {"north_star": {...this shape...}}. Nothing here
    parses or migrates that automatically -- every current reader
    (nodes.prepare_run, etc.) already treats north_star as an opaque
    passthrough, and northstar_graph.py's audit refuses outright with a
    clear message if it finds a plain string instead of this shape,
    pointing at `outer-loop northstar edit` rather than guessing."""

    purpose: str
    stakeholders: list[Persona] = Field(default_factory=list)
    capabilities: list[NorthStarItem] = Field(default_factory=list)
    invariants: list[NorthStarInvariant] = Field(default_factory=list)
    qualities: list[NorthStarItem] = Field(default_factory=list)
    boundaries: list[NorthStarItem] = Field(default_factory=list)
    delivery: list[NorthStarItem] = Field(default_factory=list)
    acceptance_criteria: list[NorthStarAcceptanceCriterion] = Field(default_factory=list)


class ElicitationOutput(BaseModel):
    """The raw shape both the Elicitation Agent and the Spec-Delta
    Translator must return (same schema, see prompts.py). Validated via
    llm.call_json_validated immediately after the LLM call -- this is
    what stands between "an LLM produced some JSON" and "a task_spec
    field a deterministic router is allowed to read." Code (nodes.py)
    fills in task_spec_id/version/source/parent_spec_id afterward; the
    LLM is only ever trusted for these three fields."""

    objective_summary: str
    acceptance_criteria: list[AcceptanceCriterion]
    confidence: Literal["low", "medium", "high"]


class TaskSpec(BaseModel):
    task_spec_id: str
    version: int
    source: Literal[
        "elicitation",
        "structural_precondition_failure",
        "evaluation_feedback",
        "human_override",
    ]
    objective_summary: str
    acceptance_criteria: list[AcceptanceCriterion]
    confidence: Literal["low", "medium", "high"]
    parent_spec_id: Optional[str] = None
    backlog_id: Optional[str] = None  # traces a v1 spec back to the
                                       # BacklogEntry it was selected from;
                                       # None for v2+ (those descend from
                                       # translate_spec_delta, not a
                                       # backlog entry -- see parent_spec_id)


class Observation(BaseModel):
    """One piece of real-world signal about a promoted run -- something a
    human noticed in production. Logged as a plain fact
    (backlog_graph.log_observation), not through any interrupt/graph
    node -- there's no "next action" a router needs to branch on, so it
    doesn't need one. Read back later (backlog_graph.list_observations)
    to paste into an observation-feedback drafting session (see
    outer_loop_observation_feedback_system_prompt.md), which still
    produces backlog entries through the ordinary await_elicitation
    call -- this model exists only to make the observation itself a
    real, git-backed record instead of something that lives only in
    someone's memory or a chat transcript."""

    observation_id: str
    run_id: Optional[str] = None  # e.g. "my-project/run-1" -- which
                                    # promoted run this concerns, if any
    summary: str
    evidence: dict[str, Any] = Field(default_factory=dict)  # freeform:
                                    # links, quotes, metrics, whatever
    logged_at: str


class BacklogEntry(BaseModel):
    """One drafted-and-ready candidate task in a project's backlog --
    produced once by the backlog-drafting graph's await_elicitation node
    (see backlog_graph.py / backlog_nodes.py), immutable afterward. Not a
    TaskSpec: no version/source/parent_spec_id, since those are concepts
    that only make sense once a run has actually selected this entry and
    prepare_run has turned it into that run's task_spec v1."""

    task_spec_id: str  # the backlog entry's own id (doubles as its filename)
    objective_summary: str
    acceptance_criteria: list[AcceptanceCriterion]
    confidence: Literal["low", "medium", "high"]
    created_at: str


class ArtifactSubmission(BaseModel):
    """What the operator hands back at manual resume. No artifact_type,
    no locator -- reachability is solved by the Makefile/AGENTS.md
    contract, not by declaring what kind of thing got built."""

    harness_used: str
    commit_sha: str
    inner_loop_gate_status: Literal["passed", "failed"]
    submitted_at: str
    builder_session_id: Optional[str] = None
    workflow_receipt: Optional[dict[str, Any]] = None


class EvaluationFinding(BaseModel):
    acceptance_criterion_id: str
    persona_id: str
    grading_provider: str
    passed: bool = Field(alias="pass")
    score: Optional[float] = None
    reason: str
    commit_sha: Optional[str] = None  # the exact artifact version this
                                        # finding is about -- the run's
                                        # submission.commit_sha, or (for a
                                        # north-star audit) the audit's
                                        # source_commit. Optional only for
                                        # back-compat with findings recorded
                                        # before this field existed; every
                                        # new finding sets it.
    statement: Optional[str] = None  # the acceptance criterion's own
                                       # statement text, copied down at
                                       # write time (nodes.evaluate /
                                       # northstar_graph.evaluate_northstar)
                                       # -- same self-contained-record
                                       # rationale as commit_sha above.

    # --- Level 7, Gate 1: a judge may say "I cannot tell" -----------------
    # `verdict` is the three-valued truth; `passed` stays the two-valued
    # gate every existing consumer reads, and is forced to False whenever
    # verdict is "unknown" -- an unknown NEVER promotes a run or counts as
    # a pass, but metrics (judge_metrics.py) can tell it from a real fail.
    # Findings written before this field existed have verdict=None and are
    # normalized to "pass"/"fail" from `passed` on load.
    verdict: Optional[Literal["pass", "fail", "unknown"]] = None
    # Provenance, pinned per finding so a score is always attributable to
    # an exact judge: model id, judge-prompt version (judge_prompts.py),
    # the policy snapshot hash it was retrieved with (Gate 2), the rubric
    # dimension it grades, and the fresh session it ran in.
    judge_model: Optional[str] = None
    judge_prompt_version: Optional[str] = None
    policy_snapshot: Optional[str] = None
    dimension: Optional[str] = None
    session_id: Optional[str] = None

    model_config = {"populate_by_name": True}

    @model_validator(mode="after")
    def _reconcile_verdict_and_pass(self):
        if self.verdict == "unknown":
            self.passed = False
        elif self.verdict == "pass":
            self.passed = True
        elif self.verdict == "fail":
            self.passed = False
        else:
            self.verdict = "pass" if self.passed else "fail"
        return self


class FindingReview(BaseModel):
    """A human's verdict-on-the-verdict for one EvaluationFinding --
    always a separate, additive record, never a mutation of the finding
    itself (same "already committed is frozen" rule everything else in
    this package follows). Absence of a FindingReview for a given
    (scope, scope_id, acceptance_criterion_id) IS the third state
    ("unreviewed") -- there's no explicit unreviewed value stored
    anywhere; see review.py.

    reasoning_agree is a second, independent axis from verdict, added
    alongside it rather than folded into it: verdict says whether the
    judge's pass/fail matched the human's; reasoning_agree says whether
    the judge's *stated reason* is one the human would actually sign off
    on, regardless of whether the verdict happened to land correctly.
    The case this exists to catch -- human_pass agrees with the judge,
    but for a completely different reason than the judge gave -- looks
    like a clean "agree" on verdict alone and would otherwise be promoted
    into a golden/evaluation-policy entry that teaches the wrong lesson
    while looking like a success (see golden.
    GoldenCaptureReasoningMismatch, which refuses exactly that case).
    Optional and defaults to None (not False) because most reviews to
    date never recorded an opinion on reasoning at all -- None means "no
    opinion given," same "absence, not a stored default" discipline this
    model already follows for the record's own existence. Only
    meaningful when verdict=="agree"; a disagreeing verdict already means
    the judge's reasoning led somewhere the human didn't follow, so
    reasoning_agree is typically left unset there (not enforced -- a
    reviewer who wants to note it anyway may)."""

    review_id: str
    scope: Literal["run", "audit"]
    scope_id: str  # e.g. "run-2", or a northstar audit_id
    acceptance_criterion_id: str
    commit_sha: str  # the finding's own commit_sha, copied down so a
                       # review record is self-describing too
    human_pass: bool
    verdict: Literal["agree", "disagree"]
    reasoning_agree: Optional[bool] = None
    note: str = ""
    reviewer: str = ""
    reviewed_at: str
    # Level 7 label provenance (additive; old records stay valid). Where the
    # human's verdict came from, because only some labels may gate the judge:
    #   blind           -- committed before the judge's verdict or critique was shown
    #   committed_first -- committed after seeing the verdict, before the discussion
    #   discussed       -- formed in conversation with the judge (teaches lessons;
    #                      never counts toward the authority ladder)
    provenance: Optional[Literal["blind", "committed_first", "discussed"]] = None
    commit_id: Optional[str] = None
    selection: Optional[dict] = None  # audit_sampler: {draw_id, slice, prob}


class EvaluationPlanCriterion(BaseModel):
    """One acceptance criterion's entry in an EvaluationPlan -- where and
    how to check it against the artifact that now actually exists,
    decided once instead of rediscovered per criterion at evaluate time.
    Investigative only: nothing here is a verdict (see EvaluationPlan)."""

    check_id: str  # matches an acceptance_criteria[].id on this run's
                    # task_spec -- not cross-checked at this model's
                    # level; evaluate() (nodes.py) is what looks this up,
                    # and treats a miss the same as no plan entry at all
    location: str
    method: Literal[
        "read-code", "run-script", "use-live-artifact", "read-output-file",
        "use-cloud-browser",  # like "use-live-artifact", but the live artifact is
                               # graded by an external agent (a cloud Claude Code/
                               # Cowork session driving a real browser against the
                               # artifact over the LAN) instead of outer_loop's own
                               # promptfoo eval call -- see northstar_graph.
                               # await_cloud_findings and mcp_server.
                               # northstar_audit_submit_findings. Never resolved by
                               # plan_executor.resolve_via_plan (falls through, same
                               # as "use-live-artifact"); routed entirely by
                               # northstar_graph.evaluate_northstar's own bucketing.
    ]
    verification_notes: str
    script: Optional[str] = None  # shell command/content, only meaningful
                                    # for method="run-script"
    locked: bool = False  # north-star audits only (see northstar_graph.
                            # resolve_plan_reuse) -- when True, this
                            # entry carries forward unchanged into every
                            # future audit's plan regardless of how far
                            # master's HEAD has moved, and a later
                            # submission can't silently override it for
                            # the same check_id; only meaningful there,
                            # since a per-run plan is never reused across
                            # runs the way a north-star plan is reused
                            # across audits. Ignored (default False, no
                            # effect) everywhere else.


class EvaluationPlan(BaseModel):
    """compile_evaluation_plan's output (opt-in stage -- see
    graph.start_run(enable_evaluation_plan=...)), submitted at manual
    resume of await_evaluation_plan via graph.resume_evaluation_plan.
    Investigative, not a grading pass -- evaluate() is still what decides
    pass/fail; this only decides how each criterion *should* be checked."""

    source_commit: str
    criteria: list[EvaluationPlanCriterion]


class Escalation(BaseModel):
    # Note: there is no "elicitation_output_invalid" here. North star and
    # elicitation are manual handoffs in the separate backlog-drafting
    # graph (see backlog_graph.supply_north_star / .supply_elicitation),
    # validated synchronously before that graph ever sees them -- a
    # malformed bundle raises ValueError at that call, it never becomes an
    # in-graph escalation, in either graph. spec_delta_output_invalid/
    # evaluation_output_invalid are still real: translate_spec_delta and
    # evaluate remain agentic, in this (the per-run) graph.
    trigger_reason: Literal[
        "low_elicitation_confidence",
        "structural_precondition_repeated_failure",
        "stylistic_only_spec_delta",
        "simulated_real_disagreement",
        "north_star_unachievable",
        "outer_loop_directory_tamper",
        "spec_delta_output_invalid",
        "evaluation_output_invalid",
        "other",
    ]
    context: dict[str, Any] = Field(default_factory=dict)


class OuterLoopState(TypedDict, total=False):
    project_id: str
    run_number: int
    run_branch: str
    workspace_path: str
    worktree_path: str
    north_star: Any  # str (pre-v3 projects) or NorthStar.model_dump() (v3+) -- see module docstring
    personas: list[dict]
    backlog_entry: dict       # BacklogEntry.model_dump() -- set by
                               # graph.start_run(...) before the first
                               # invoke; prepare_run reads it once and
                               # turns it into task_spec v1 below

    task_spec: dict           # TaskSpec.model_dump()
    outer_loop_commit_sha: str  # HEAD of the run worktree right after the
                                 # outer loop's own last commit -- the
                                 # baseline for tamper detection
    run_base_sha: str  # worktree HEAD at run start, before any builder commit; never overwritten

    submission: Optional[dict]           # ArtifactSubmission.model_dump()
    precondition_status: Optional[str]   # "passed" | "failed"
    precondition_fail_reason: Optional[str]

    external_findings: Optional[list[dict]]  # strict-mode independent client findings
    external_review_receipt: Optional[dict]  # strict-mode reviewer identity/evidence
    evaluation_findings: Optional[list[dict]]  # EvaluationFinding.model_dump(by_alias=True)
    learning_evidence: Optional[dict]  # contained real-project learning capture result (only when enabled)

    runtime_guard_mode: Optional[str]  # pinned execution-policy mode at run creation
    evaluation_plan_enabled: bool  # set once at start_run() and
                                     # never changed mid-run; on by
                                     # default -- see graph.start_run and
                                     # cli.py's --disable-evaluation-plan
    evaluation_plan: Optional[dict]  # EvaluationPlan.model_dump(), set by
                                       # await_evaluation_plan once resumed;
                                       # None if the stage is disabled, or
                                       # hasn't run yet this cycle

    escalation: Optional[dict]
    outcome: Optional[str]   # "promoted" | "escalated"
    promoted_commit_sha: Optional[str]  # master HEAD after promote_run's
                                         # merge -- must be schema-declared
                                         # or langgraph>=1 drops it from
                                         # state (breaks _harness step [10])


class BacklogDraftState(TypedDict, total=False):
    """State for the separate backlog-drafting graph (backlog_graph.py) --
    no worktree, no run_branch, nothing run-scoped at all. This graph's
    only job is to produce a project's north_star (once) and, each time
    it's invoked, one new BacklogEntry plus whatever persona_pool
    additions that entry needed."""

    project_id: str
    workspace_path: str

    north_star: Optional[Any]      # seeded from workspace/<id>/.outer_loop/north_star.json
                                     # if it already exists; None on a project's first draft.
                                     # str (pre-v3) or NorthStar.model_dump() (v3+) -- see
                                     # module docstring
    persona_pool: list[dict]        # seeded from personas.json; [] if none yet

    backlog_entry: Optional[dict]   # BacklogEntry.model_dump() -- this session's output


class NorthStarAuditState(TypedDict, total=False):
    """State for the north-star audit graph (northstar_graph.py) --
    project-scoped like BacklogDraftState (no worktree, no run_branch),
    not run-scoped like OuterLoopState. Checks the project's own promoted
    state (master) against NorthStar.acceptance_criteria, reusing the
    same await_evaluation_plan -> evaluate router shape as the per-run
    graph (plan_executor, rubric_renderer, evaluation_runner), just
    pointed at workspace_path instead of a run's worktree_path."""

    project_id: str
    workspace_path: str  # the project's real workspace -- where the
                           # audit's own plan/findings/error records get
                           # committed permanently (.outer_loop/audits/<id>/)
    audit_worktree_path: str  # a DISPOSABLE checkout of master (git_ops.
                                # create_audit_worktree), not the real
                                # workspace -- this is what the evaluating
                                # agent actually gets pointed at, since
                                # rubric_renderer hands it sandbox_mode=
                                # "danger-full-access", which should never
                                # be the project's own live workspace
                                # checkout, same reasoning create_run's
                                # per-run worktree already follows
    audit_id: str
    source_commit: str  # master's HEAD at audit start -- the exact
                          # artifact version this audit is about
    acceptance_criteria: list[dict]  # NorthStar.acceptance_criteria,
                                       # snapshotted at audit start
    evaluation_plan: Optional[dict]   # EvaluationPlan.model_dump() once submitted
    evaluation_findings: Optional[list[dict]]
    outer_loop_commit_sha: str
    environment_ready: bool  # set by prepare_audit_environment -- False
                               # routes straight to END (see
                               # route_after_prepare_audit_environment)
                               # instead of ever reaching
                               # await_northstar_plan
    plan_reuse_needs_input: bool  # set by resolve_plan_reuse -- False
                                    # means the prior plan (whole, or its
                                    # locked entries alone) was enough to
                                    # proceed straight to evaluate_northstar
                                    # with no pause; True means await_
                                    # northstar_plan still needs to run,
                                    # see route_after_resolve_plan_reuse
    plan_reuse_carried_entries: list[dict]  # EvaluationPlanCriterion
                                              # dicts carried forward from
                                              # the prior plan (locked, and
                                              # still matching a current
                                              # criterion) -- shown to
                                              # await_northstar_plan's
                                              # investigator as already-
                                              # decided, and force-merged
                                              # back into whatever they
                                              # submit so a lock can't be
                                              # silently overridden.
    external_findings: Optional[list[dict]]  # EvaluationFinding dicts for
                                               # every method="use-cloud-browser"
                                               # criterion in the resolved plan,
                                               # submitted via northstar_graph.
                                               # submit_northstar_findings and
                                               # threaded straight into
                                               # evaluate_northstar's bucketing --
                                               # see await_cloud_findings. None
                                               # (the default) whenever the active
                                               # plan has no such entries; that
                                               # node then never interrupts at all.
