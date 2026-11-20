# Claude Desktop Principal — standardized Executor /goal template

Use in the **existing owner-authorized Plannotator project thread** for
every Claude Code delegation when goal mode is enabled. Do not create a
parallel authorization record.

## Principal manifest checklist

Project and task record:
- Project ID / task ID / exact run-N identity
- Approved North Star reference and content SHA-256
- Approved task specification reference and content SHA-256
- Manifest version, content SHA-256 and human approval reference
- Same Plannotator thread ID to which evidence will be published
- Playbook names and their current source SHA-256
- Allowed worktree and protected project/data boundaries
- Explicit acceptance criteria: positive *and* negative tests
- Required GUI/test evidence and real test commands
- Timeout and max-turn caps (default 3600s, 48 turns)
- Stop conditions: permission/owner review, sandbox, quota, missing source
- Independent factory audit requirements after the Executor self-evaluation

## Contract construction

Create the exact JSON contract described in
docs/EXECUTOR_GOAL_DELEGATION_V1.md from the approved manifest and thread.
Use the existing executor_vnext_enqueue MCP tool with a goal_contract object
and the full task text/playbook names. The factory refuses missing or
mismatched contracts once OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1=1.

The delegated native stop condition is generated deterministically from
the contract, even for a simple task. The full task remains in the
appended system instructions. No Principal prompt or Plannotator message
is treated as proof of role authentication by itself.

## Standardized owner-readable Plannotator message

### Execution authorization
- North Star: [exact verified ref and hash]
- Task spec: [exact verified ref and hash]
- Manifest: [version/hash]
- Owner approval: [actual approval evidence]
- Run/worktree: [identity]
- Executor: Claude Code /goal under factory durable worker
- Goal acceptance: [measurable criteria]
- Proof required: [test output, commit and artifacts]
- Budgets: [max turns, timeout]
- Stop/boundaries: [forbidden operations, permission controls]
- Independent evaluation: [reviewer and frozen criteria]

### At completion
- Executor status: SELF_EVALUATED_PASS / INCOMPLETE / FAILED / BLOCKED
- Native goal evaluator verdict: UNVERIFIED unless independently observed
- Job ID / session ID / pinned HEAD
- Goal contract SHA256 / evidence manifest SHA256
- Test results and UI captures (real only)
- Blockers and external review state
- Never label any approval, merge, deployment or independent review
  as completed just because Claude Code says its /goal was met

## Owner decision boundary

The source PR and its deployment may be authorized and reviewed separately
from enabling live goal mode. Before a real delegation: confirm hardened
sandbox, actual hook support, owner approval, worktree binding, and available
Claude Code usage. Existing project pauses remain binding.
