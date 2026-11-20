# Bridge runbook — factory whole-lifecycle smoke v1

This runbook accompanies the first dedicated factory-system smoke PR. It
does not authorize production mutation, project dispatch, or lifecycle activation.

## Target and safety

- GitHub: hendragon4637/outer-loop
- AI-device checkout: /opt/aipc/meta-outer-loop-system
- Runtime user: aipc
- Production state: /opt/aipc/meta-outer-loop-system/outer-loop-home
- Paused example project: ultra-example-proj (DO NOT TOUCH)
- Existing Executor lifecycle handoff: remain DISABLED
- Swap: remain 0; no OpenCode, Promptfoo, Claude Code or local LLM test calls
- Main task: validate tests/docs, fix test issues via the same PR branch;
  merge/deploy only on a separate, explicit integration authorization.

## A. Start from the exact GitHub PR

Read all additions and actual current master. Reconcile the role matrix
against current MCP server, graph, runtime guard, jobstore, RAIB and FIES.
Check current device state read-only, but run the suite ONLY in a disposable
isolated staging checkout with the project environment.

No source edits or test-run reports should be created in production CAS,
checkpoints, catalog, worker queues, Plannotator threads or user worktrees.

## B. Focused validation commands

Use the current repository Python environment and user aipc:

  python -m compileall -q outer_loop tests/test_factory_system_smoke.py tests/test_factory_smoke_report.py
  python -m pytest -q tests/test_factory_smoke_report.py
  python -m outer_loop.factory_smoke_runner
  python -m pytest -q

The report directory is printed by the runner and placed in /tmp by default.
Keep report.json, report.md, junit.xml and pytest.log with SHA256 hashes.

Investigate failures against actual code and fix proven compatibility defects
on the feature branch. Re-run focused cases plus full suite. Do not loosen
assertions simply to make them pass. Do not paper over actual failures with
mocked shortcuts that erase the stage under test.

## C. Actual system role and stage verification

Compare documented actors to live authenticated MCP scopes. Principal,
Builder, Tester, internal Reviewer and external Reviewer are distinct roles.
A client label or two session IDs cannot prove independent reviewer identity.
Exercise denied operations against disposable fake tokens in the offline suite,
not against live production credentials.

Verify that the real graph promotes a fixture only after valid builder and
external-review submissions, and escalates a failing criterion. Verify FIES
observe receipt without claiming true self-improvement.

Check run-N worktree-bound Executor queue and evidence behavior with a fake
Claude transport. Never launch paid Claude or a live user project for this test.

Test RAIB source verification, preview absence/availability, rights status and
chart remote URL rejection. Existing native chart GUI evidence from PR #105 is
previously reported operational evidence; this smoke suite does not re-create
or certify production GUI.

## D. Production read-only checks (separate from offline smoke)

After staging tests pass, inspect only:
- current production deployed HEAD and dirty state;
- active services and required MCP tool schemas;
- runtime guard flags, zero-swap, worker health;
- RAIB CAS integrity summaries, pending quality statuses;
- FIES/REA presence and reported counts;
- existing Plannotator verification thread read-back and displayed images
  if actual GUI tools are available and allowed.

Do not run mutating tests in production, enqueue an Executor, test merge
actions or create another user project there. Separate operational evidence
from local test simulation in the final report.

## E. PR and reporting

- Keep this PR unmerged and production unchanged during initial development.
- Fix failures on the same branch, add corresponding regression assertions.
- Record exact Git HEAD, source and test commands, counts, skips, report
  directory and hashes, any staging tool limitations, and the remaining
  LIVE-xx items NOT_TESTED.
- Publish a staged report in a separate Plannotator thread only if authorized
  and tool access exists; otherwise return the report paths and summary.
- An optional future CI workflow should run with zero secrets, limited scope
  and controlled private-repo minutes. Do not activate one without review.
- If the user later explicitly authorizes merge and deployment, preserve
  existing source/config/catalog state and use the established guarded
  procedure with rollback and minimal service restart.

## F. Acceptance criteria

1. All SC-01..SC-10 offline smoke cases PASS; explicit test doubles documented.
2. Report JSON and Markdown distinguish positive, negative, simulated and
   not-run live gates; parser detects failed/skipped cases.
3. No production data/threads/Claude execution affected.
4. Full repo regression suite passes with known skips documented.
5. Role/lifecycle specification matches actually deployed code and tool names.
6. PR open with tested head, honest unverified limitations, no deployed claim.
7. Report is reproducible without the user's connected GitHub/AI account.

If a positive trust-backed lifecycle handoff cannot be demonstrated, keep the
feature disabled and record LIVE-02 as NOT_TESTED. No relaxation is permitted.
