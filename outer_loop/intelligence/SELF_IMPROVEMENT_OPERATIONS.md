# Factory dogfooding operations — v20.5

The factory is an internal product/customer. It can create a bounded improvement mission against its own Git repository, work in a separate Git worktree, run a small fixed set of shell-free checks, and emit a hash-bound local review bundle. This is candidate generation, not autonomous release.

## Authority model

- A mission records the baseline commit and creates a dedicated branch/worktree under `$OUTER_LOOP_BASE_DIR/self_improvement/worktrees/`.
- The worker must operate only inside that worktree. Do not mount production credentials, provider subscription sessions, SSH keys, deployment tokens, or production databases there.
- The built-in check runner accepts only `pytest` and `compileall`; it never accepts arbitrary shell commands. Network access is not granted by this runner.
- Proposal generation includes tracked and untracked text changes, changed-file inventory, baseline/candidate commit IDs, check outcomes, and a SHA-256 digest.
- Security, evaluator, policy, FIES, and deployment-control paths are flagged as protected. Such proposals are blocked from normal review and require a separate administrator-led process.
- No command in this feature pushes, opens a remote pull request, merges, deploys, changes credentials, or authorizes itself. Human release authority remains external.

## CLI

```bash
# Create an isolated mission from a clean repository checkout.
outer-loop fies self-improvement-create \
  --repo /path/to/outer_loop_v20 \
  --title "Improve goal convergence regression coverage" \
  --objective "Add tests for ambiguous acceptance criteria and verify no regression in existing goal flows"

# Inspect the mission and changed files.
outer-loop fies self-improvement-list
outer-loop fies self-improvement-inspect MISSION_ID

# Run fixed checks in the isolated worktree.
outer-loop fies self-improvement-check MISSION_ID --check compileall
outer-loop fies self-improvement-check MISSION_ID --check pytest

# Emit the review bundle after candidate work is complete.
outer-loop fies self-improvement-propose MISSION_ID
```

The proposal is written under `$OUTER_LOOP_BASE_DIR/self_improvement/proposals/`. The worker may edit files in the mission worktree before proposing. The mission branch is local; the proposal command does not commit candidate changes. This preserves a transparent diff without requiring credentials or Git author configuration.

## Required human/independent review before release

1. Confirm the baseline commit is the intended source revision.
2. Inspect the complete proposal diff and SHA-256; do not rely only on the summary.
3. Have an independent reviewer run relevant tests and inspect security, dependencies, privacy, and user-intent impact.
4. Compare candidate and baseline on the same frozen regression/holdout datasets and evaluator versions. A green unit-test result alone is insufficient.
5. Verify rollback and migration steps, then use the normal protected GitHub/release workflow with explicit maintainer approval.
6. Record the resulting commit, release decision, and post-release outcomes in FIES.

## Current limitations

- This is a controlled worktree/check/proposal vertical slice, not a fully autonomous coding agent. Mission creation does not itself generate code or invoke an LLM; a separately authorized worker must be configured to work in the supplied path.
- Only `pytest` and `compileall` are wired as checks. Full factory regression, holdout evaluation, independent Outer Loop audit, and GitHub PR creation are not yet orchestrated end-to-end.
- The protected-path list is a guardrail, not a complete security boundary. Reviewers must inspect renames, generated files, dependency changes, and indirect policy changes.
- The runner is not a hardened container. Run it on a disposable, least-privilege host/container with resource limits and network restrictions for untrusted candidate code.
- Tests run in this development environment validate the module's Git/worktree behavior; they do not prove the target Ubuntu host, provider runtimes, or production release workflow.
