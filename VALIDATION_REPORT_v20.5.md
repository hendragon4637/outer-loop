# Outer Loop v20.5 — Validation Report

**Baseline:** v20.4 FIES + dogfooding update  
**Update:** controlled self-improvement worktree and proposal workflow  
**Date:** 2026-10-30

## Delivered

- `outer_loop/intelligence/self_improvement.py`: creates isolated Git worktrees from a clean, explicit baseline; stores mission metadata outside the candidate worktree; records authority limits; inspects candidate state; runs fixed shell-free checks; and emits hash-bound local proposal bundles.
- CLI commands under `outer-loop fies`: `self-improvement-create`, `self-improvement-list`, `self-improvement-inspect`, `self-improvement-check`, and `self-improvement-propose`.
- Proposal inventory includes tracked and untracked files. Protected evaluator, policy, FIES, security, and deployment-control paths are flagged and block normal review status.
- Check runner allowlists only `pytest` and `compileall`, with bounded timeouts. Arbitrary shell commands are rejected.
- No push, remote PR creation, merge, deployment, credential handling, or automatic release authority is implemented.
- Operating guide: `outer_loop/intelligence/SELF_IMPROVEMENT_OPERATIONS.md`.
- Package version incremented to `0.20.5`.

## Validation

| Check | Result |
|---|---|
| `python -m compileall -q outer_loop tests` | Passed |
| Focused FIES + self-improvement tests | 12 passed |
| Isolated Git worktree creation and baseline capture | Passed |
| Protected control-file proposal block | Passed |
| Untracked-file diff inclusion | Passed |
| Arbitrary command rejection | Passed |
| Mission path traversal rejection | Passed |
| Full existing test suite | Not run; repository runtime dependencies (including LangGraph) are not installed in this build environment |
| CLI runtime integration | Not validated against full application dependency stack |
| Ubuntu deployment, real agent worker, full regression/holdout campaign, independent Outer Loop audit, GitHub PR, merge/deploy | Not tested / not implemented end-to-end |

## Operational boundary

This release enables controlled dogfooding infrastructure, not an autonomous self-modifying production factory. A separately authorized worker must implement candidate changes in the worktree. A reviewer must independently evaluate the candidate and a human maintainer must use the existing protected release process. The worktree runner is not a hardened sandbox; run untrusted work in a disposable least-privilege environment with resource and network restrictions.
