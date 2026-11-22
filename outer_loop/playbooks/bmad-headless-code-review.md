# BMAD code review — headless adaptation (primary method: bmad)

Faithful, non-interactive adaptation of the BMAD `bmad-code-review` workflow (gather context -> parallel review layers -> triage -> present). The interactive skill needs a user, `uv`, `gh` and sprint files; none exist in a headless Executor, so this procedure replaces its activation steps. **Never ask the user anything.** Do not invoke interactive skills.

## Rules
- Review target = the committed `HEAD` against the run base commit given in the task (never uncommitted edits).
- Layers run as separate FOREGROUND subagents (Task/Agent tool), read-only. Never background them, never end your turn to wait.
- You (the lead) triage. Ignore severity labels subagents assign.

## Steps (report each in `bmad.steps_completed` as: gather_context, review, triage, present)
1. **gather_context** — `git diff <base>..HEAD` (read-only), the frozen acceptance criteria, and the changed files. Note the review mode (`full` when criteria exist).
2. **review** — launch three layers together:
   - **Blind Hunter**: sees only the diff; finds defects without project context.
   - **Edge Case Hunter**: boundaries, empty/negative/duplicate inputs, ordering, idempotency, error paths.
   - **Acceptance Auditor**: maps each frozen criterion to code and to a passing test; flags any criterion without evidence.
   A layer that fails or returns nothing is listed in `bmad.failed_layers`; continue with the rest.
3. **triage** — normalize every finding (id, source layer, title, detail, location). For each, verify the claim at the cited location and follow callers/guards. Render exactly one verdict: `high`, `medium`, `low`, `false` (state what disproves it) or `maybe-false` (state what would settle it). Group survivors by shared root cause. Never drop a finding silently.
4. **present** — summarise surviving findings. For each `high`/`medium` finding: have the Builder repair it, commit, and re-run the Tester on the new HEAD; then re-review the delta. `low`/`maybe-false` are recorded, not fixed.

## Required evidence in the final report (`bmad` object)
`{"playbook": "bmad-headless-code-review", "steps_completed": [...], "failed_layers": [...], "findings": {"high": n, "medium": n, "low": n, "false": n, "maybe_false": n}}`

An empty review is only acceptable if all three layers actually ran. Do not claim a step you did not perform.
