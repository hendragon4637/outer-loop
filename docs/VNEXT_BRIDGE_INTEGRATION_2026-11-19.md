# Bridge integration/deployment contract — Principal, lifecycle and RAIB vNext

**Source:** feature/principal-lifecycle-raib-evidence-v2 of
hendragon4637/outer-loop. This branch contains code candidates, not a live
deployment. Use the full ZIP handoff package for prompts and acceptance matrix.

## Prohibited side effects until gates pass

Do not enqueue/launch headless Claude Code, alter any production reference
quality, reinitialize existing projects, modify the paused ultra-example-proj,
or merge/deploy on the strength of source unit tests alone. Do not use
OpenCode/Promptfoo. Do not enable a full automatic self-PASS -> run_resume
transition. Do not claim independent review based on a shared Principal token.

## Integration steps

1. Inspect GitHub PR and exact branch SHA, current production Git SHA,
   worktree cleanliness, jobs/active services, free disk/RAM and swap state.
2. As user aipc, use an isolated staging checkout; keep the current production
   checkout, CAS and catalog untouched.
3. Compile all changed Python files; run targeted tests and the full repo
   test suite with the repository's venv. Record outputs and test counts.
4. Run safety review for the Principal contract, role checks and shell
   fallback. Confirm the seven proposed MCP tools are visible after staging.
5. Test multi-intent retrieval with UI/UX AND analytics domains, separately,
   across legacy and vNext indexes. Confirm explicit coverage gaps and
   pending/approved status, with no fabricated source records.
6. Test extraction of real owner-vetted package members in staging and
   confirm source hashes, deterministic extraction receipt, no source
   mutation and no approval promotion.
7. Test Plannotator evidence pack publication to a disposable, registered
   staging thread. Verify each requested category has its own section and
   real preview attachment if available. Read back text and inspect a GUI
   screenshot via computer-use-linux to verify attachment rendering.
8. Test lifecycle status with existing canary records read-only. Use an
   isolated dummy factory run and real deterministic test gate to exercise
   gated handoff if a completed job can be prepared without using Claude.
   Negative-test no role, disabled feature, queued job, wrong worktree,
   wrong commit, altered evidence and duplicate submissions.
9. Verify that the pinned strict/observe runtime guard mode is never
   bypassed and that eval/review interruptions remain intact.
10. Confirm README and Principal Project instructions accurately describe
    capabilities, limitations, and the exact currently accessible MCP tools.
11. Record all findings in a separate Plannotator deployment thread. Fix
    failures on the feature branch with targeted tests. Avoid speculative
    improvements and unnecessary repeated exploration.
12. After explicit owner deployment approval, merge through the existing
    Git and factory gates, deploy source only, restart necessary services,
    and verify all tools and user services.
13. Leave OUTER_LOOP_ENABLE_EXECUTOR_LIFECYCLE_VNEXT=0 by default until
    independent test-gate and role enforcement are proven. Explicitly
    document any failed/untested transition; do not claim full autonomous
    factory closure.
14. Produce an evidence-backed final report with Git SHAs, unit/full test
    results, smoke evidence, Plannotator thread IDs, rollback and residual
    risks. Do not touch the owner's pending application run.

## Rollback

Preserve before-images of source, environment and services. Roll back code
via a reviewed revert commit (not a destructive force-reset); preserve all
existing CAS originals, SQLite catalogs, checkpointers, job records and
Plannotator messages. Disable the new optional transition flag and restart
only the affected service units. Verify state and report.

## Scope limits

This delivery does not create independent reviewer credentials, automatic
quality approval, automatic Git merge/deployment, universal source crawling,
semantic/vector embeddings, or guaranteed GUI preview rendering without a
native GUI check. The lifecycle MCP handoff is explicit and gated, not a
silent worker-triggered run_resume.
