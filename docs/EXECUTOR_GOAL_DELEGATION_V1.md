# Goal-aware Claude Code Executor — Principal Delegation Specification v1

**Status:** feature-gated source candidate until Bridge validates. No Claude model call was used to develop this PR.

## 1. Native /goal research

Sources:
- https://code.claude.com/docs/en/goal
- https://code.claude.com/docs/en/cli-reference
- https://code.claude.com/docs/en/commands
- https://github.com/anthropics/cwc-long-running-agents
- https://claude.com/resources/articles/getting-started-with-loops

Native /goal is a session-scoped generator/evaluator loop backed by a prompt-based Stop hook. The fresh evaluator sees conversation evidence, not independent files or test execution. In headless mode Claude Code runs the loop to completion under a single CLI invocation:

~~~sh
claude -p "/goal all specified criteria are satisfied" \
    --output-format stream-json --verbose --max-turns 12
~~~

The maximum completion-condition length is 4,000 characters. Goal conditions can include a turn or time stopping clause. The separate worker timeout still bounds the subprocess. /goal requires CLI >=2.1.139 and an effective settings/trust configuration that allows hooks. It is blocked by disableAllHooks or allowManagedHooksOnly managed restrictions. /goal does not change permission mode. Native resumptions can reset goal counters, so v1 conservatively refuses automatic goal resumes. Successful CLI exit and nonempty text do **not** establish a machine-authenticated goal-achieved verdict or independent factory approval.

## 2. Delegation architecture

Owner -> Claude Desktop Principal -> approved North Star, task spec, manifest and Plannotator thread -> scoped delegation contract -> existing MCP executor_vnext_enqueue -> durable jobstore/worker -> native headless Claude Code /goal -> immutable task/goal/test evidence -> independent external reviewer and owner approval gates -> separate authorized merge/deployment.

The Principal and owner define the North Star; each delegated task has a bounded and testable completion condition. This policy applies to **simple and complex tasks alike** once enabled. It does not create a second scheduler, new worker, or substitute for FIES/Outer Loop audits.

## 3. Standardized required JSON contract

Each goal contract is a JSON object containing exactly:

~~~json
{
  "schema_version": "executor-goal-contract.v1",
  "north_star_ref": "project:demo/northstar-v1",
  "north_star_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "task_spec_ref": "project:demo/task-42",
  "task_spec_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "manifest_version": "manifest-v3",
  "manifest_sha256": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
  "approval_ref": "plannotator:explicit-approval-42",
  "thread_id": "thread-123",
  "run_id": "run-1",
  "acceptance_criteria": [
    "Implementation matches frozen task acceptance scope",
    "Required tests exit zero"
  ],
  "evidence_requirements": [
    "Record exact test command and exit code",
    "Record artifact source SHA, worktree commit and GUI capture where applicable"
  ]
}
~~~

The SHA values shown are synthetic placeholders, NOT valid owner approvals. The Principal must obtain actual references, hashes and approval evidence from the genuine factory state and thread. Python validates syntax, bounds, duplicate criteria and exact run/thread identity. It cannot authenticate source provenance or permissions on its own. The owner-approved source of truth is the existing factory lifecycle, not a JSON assertion.

The task text and selected Git-backed playbooks are stored as a private, content-hashed executor evidence file and passed to Claude via --append-system-prompt-file. Using a file avoids leaking long task content into the OS process command line and avoids a single oversized CLI argument. The separate /goal CLI user prompt contains a short native stop condition, including the declared North Star, manifest and task identifiers, explicit acceptance criteria, required evidence and bounds. The default Claude Code system/tool safety prompt is retained.

## 4. Flags, compatibility, evidence

- Existing OUTER_LOOP_ENABLE_EXECUTOR_VNEXT still gates the native Executor.
- New OUTER_LOOP_ENABLE_EXECUTOR_GOAL_V1 defaults OFF. With OFF, existing calls/queued jobs remain backward-compatible; supplying a goal contract is rejected.
- With ON, *every* newly delegated Claude Code job requires a contract. The worker revalidates it before the Claude process starts.
- If OUTER_LOOP_SANDBOX_DISABLED=1 the new goal path rejects execution. Do not blindly change this control to satisfy a test.
- Goal mode rejects resume_session_id until a bound and cumulatively budgeted resume contract is implemented.
- Claude Code must report version >=2.1.139 before an LLM invocation; version detection uses only --version and consumes no model credits.
- The private executor evidence root records goal-contract.json, goal-condition.txt, delegation-instructions.txt, task.json (goal hash), raw Claude events, real test/artifact evidence, and final self-result.
- Goal verdict is explicitly UNVERIFIED: raw stream is not currently treated as an authenticated native evaluator result. SELF_EVALUATED_PASS preserves older worker output semantics but is not verified goal achievement and never independent approval.
- No automatic merge, deployment, RAIB quality promotion or activation of disabled lifecycle handoff.

## 5. Staging validation

~~~sh
python -m compileall -q outer_loop/goal_delegation_v1.py outer_loop/executor_vnext.py
python -m pytest -q tests/test_goal_delegation_v1.py
python -m pytest -q tests/test_factory_system_smoke.py
python -m pytest -q
~~~

Perform read-only Python/SQLite/CAS and MCP compatibility diagnostics in production. Tests must run in disposable worktrees using mocked Claude and Plannotator; they must never consume Claude subscription usage or mutate live references. Run a real bounded /goal canary only when the owner has authorized it, credits/quota are available, effective hooks settings permit it, and hardened sandbox is demonstrably active.

A separate authenticated reviewer must evaluate source changes and the result before merging under any existing branch protection. Deploy code with the goal flag OFF first if live sandbox is not ready. Only enable new goal delegation after sandbox remediation, verified canary and separately authorized rollout. Source deployment itself does not prove live goal completion.

## 6. Risks and limitations

The v1 contract declares manifest/approval hash references but does not itself authenticate Plannotator or owner signing. This is intentionally not misrepresented as a security proof. It does not implement unlimited autonomous resumption, override rate limits, unpause projects, enable factory lifecycle handoff, use OpenCode/Promptfoo, or replace independent outer-loop evaluation. ChatGPT Bridge cannot acquire Claude Code's native /goal merely from a prompt; only an actual Claude Code CLI session can execute that command.
