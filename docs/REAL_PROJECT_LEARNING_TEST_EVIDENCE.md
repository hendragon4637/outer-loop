# Bridge verification evidence

Date: 2026-11-13 (Asia/Jakarta)
Base: `master` at `a88d583078e1167a0b109136d2bf7e379ba1ad3d`
Environment: Ubuntu AI device, Python 3.12, zero swap

## Deterministic tests

Focused new integration plus full strict run lifecycle:

```text
python -m pytest -q tests/test_real_project_learning.py tests/test_strict_lifecycle.py
20 passed, 2 warnings in 3.42s
```

The 15 new tests cover disabled/observe behavior, clean-success
non-eligibility, independently grounded eligibility, incomplete provenance,
replay and concurrent replay, conflicting evidence, stable pagination,
report-count mismatch, secret/reference rejection, store failure isolation,
full-run identity, actual MCP tool invocation, and offline gated promotion
success/rejection. Five strict lifecycle tests exercise the real LangGraph
interrupt/resume path with deterministic local fixtures and no model runner.

Broader safe regression (all 40 test files with no OpenCode/Promptfoo text):

```text
systemd-run --user --pipe --wait --collect \
  -p CPUQuota=200% -p MemoryMax=3G -p MemorySwapMax=0 -p TasksMax=128 \
  python -m pytest -q <40 selected test files>
498 passed, 2 skipped, 24 subtests passed in 63.75s
maximum RSS reported by /usr/bin/time: 161780 KiB
swap activity: 0
```

An initial isolated strict-lifecycle invocation failed because the transient
service PATH did not contain the already-installed `repomix` executable. It
was rerun with the existing host path and passed 5/5. No package was installed
and no product code was changed to hide that environment failure.

## Static checks

```text
python -m compileall -q outer_loop tests/test_real_project_learning.py tests/test_strict_lifecycle.py
ruff check outer_loop/learning_evidence.py tests/test_real_project_learning.py
All checks passed
mypy --follow-imports=skip --ignore-missing-imports outer_loop/learning_evidence.py
Success: no issues found
git diff --check
passed
```

Repository-wide lint/type checking is not currently clean because of existing
findings in unchanged lines and imported modules. No formatter, linter, type
checker, or security scanner was installed by this work. No dedicated secret
scanner was available; targeted source review found no subprocess, network,
model, OpenCode, or Promptfoo execution path in the new runtime module.

## Synthetic traces

- Successful direct promotion: real local Git branch, protected sensors,
  clean verification worktree and `make test`; produced a `promotion` receipt
  and `not_eligible` decision because clean success has no grounded gap.
- Rejected direct promotion: branch introduced a skipped test; sensor refusal
  remained authoritative and produced `verification=fail`, never a success.
- Full lifecycle: strict builder submission → external-review interrupt →
  promotion, with source identity `learning-run/run-1` and a run-linked receipt.
- Replay: eight concurrent insertions resulted in one logical receipt; exact
  retries return `duplicate=true`, while changed immutable evidence conflicts.

These are synthetic, offline, same-session tests. They are not an independent
FR-001 review, actual Claude Desktop invocation, live scheduler run, or live
production FIES observation.
