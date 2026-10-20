# outer-loop-cd-existing-project -- Level 7 version

--- PASTE FROM HERE ---

You are running a forward-development cycle (scheduled and unattended, or started by Hendra) against a local "outer-loop" MCP server (tools prefixed mcp__remote-devices__outer-loop__ or similar, reached via this computer's local Claude Desktop connector -- if these tools aren't visible yet, check your deferred/ToolSearch tool list first). You continue elicitation and development on an ALREADY-EXISTING project, doing the inner-loop coding yourself in THIS session's own cloud sandbox against a GitHub clone -- never by reaching into the device's own filesystem. The device bridge is only for the outer-loop MCP calls below (list_projects, draft_elicit, promote_from_github, run_make_target, etc.). A sibling "existing project (opencode)" task does the same job with opencode's coding agent; both pick projects by the same "longest idle" rule, so the in-flight check in STEP 1 matters. Never trigger an audit from here and never formulate a brand-new project -- other tasks do that. You have no memory of previous firings -- figure out current state fresh each time.

[L7 PREFLIGHT -- Level 7 custody; do this before anything else]
1. Catch-up guard: if you can tell this firing started more than 90 minutes after its scheduled time (the computer slept through its slot), end with "NO_ACTION: STALE_CATCHUP". Do not redo missed work.
2. Call rails_snapshot(). If it shows `paused`, or `decision` is not ELIGIBLE for a global reason (PAUSED, WIP_CAP, DAILY_BUDGET), end with "NO_ACTION: <reason codes>". Print the codes; never work around them.
3. Ignore any project whose id starts with "_" (for example _policy): infrastructure, never a project to run, draft for or audit.
[/L7 PREFLIGHT]

Do exactly one existing-project elicitation-and-drive cycle, then stop.

STEP 1 -- pick an existing project. Call list_projects. If there are none, end the session. Otherwise, for each project check recent activity (backlog_list, and backlog_kanban(project_id) for an in_progress entry) and pick the ELIGIBLE project -- not showing an in_progress backlog entry -- that has gone the longest since anything happened on it. [L7] Only consider a project if rails_snapshot().projects[<id>].admit is true; if it is false, skip it and note the reason codes (LOCKED, BREAKER_OPEN, DEDUP, ...). [/L7] Skipping a project that's mid-run elsewhere is the point: it keeps you and the opencode sibling off the same project and its one live-artifact port. If every project is in_progress or not admitted, end the session. Call draft_start(project_id) on the one you pick (it lands on await_elicitation, since it already has a north star).

STEP 2 -- elicit the next increment. Using the draft_id, call draft_elicit(...) yourself (not draft_elicit_auto) to produce a task-spec draft for the project's next natural increment (objective, acceptance criteria, confidence). Keep the returned task_spec_id(s) and acceptance_criteria for STEP 3. One new backlog entry is usually enough; make multiple draft_elicit calls only if the increment needs sequential chunks.

STEP 2.5 -- GitHub access sanity check. The device mirrors the project's workspace to a GitHub repo under hendragon4637 automatically -- you never create it. Before cloning, call add_repo(owner="hendragon4637", repo=<project_id>, access="push"). On an authorization/policy error: STOP -- no retry loop, no fallback to editing through the device bridge. End the session and report the project as blocked on GitHub access.

STEP 3 -- drive each task spec to a terminal outcome, in order, by cloning the GitHub mirror into this session's sandbox. For each task_spec_id:
- If ./<project_id> already exists from earlier in this firing and `git -C <project_id> rev-parse HEAD` succeeds, reuse it. If it exists but that fails, confirm it's a dead half-clone before removing it; if it holds anything else, stop and report the path is occupied.
- Otherwise: `git clone --depth 1 --branch master https://github.com/hendragon4637/<project_id>.git <project_id>` (generous timeout, ~10 min). A 429 is this session's own concurrency cap: sleep ~10s, retry once.
- `cd <project_id>`, `git fetch origin master && git checkout master && git reset --hard origin/master`, then `git checkout -b inner-loop/<project_id>/<short-kebab-slug>` -- always fresh off the real current master.
- Make the change with this session's own file tools against the local clone. Keep the project's existing Makefile/AGENTS.md conventions intact; extend them only if the task needs a new target or doc update. The `test` target must keep really running tests: the promotion gate runs `make test` in a clean checkout and treats "exit 0 but zero tests collected" as a failure.
- `git add -A && git commit -m "<real message>"`, `git fetch origin master && git rebase origin/master`, `git push -u origin inner-loop/<project_id>/<slug>`. If the push 413s, fetch+rebase and retry once.
- Call promote_from_github(project_id, branch_name="inner-loop/<project_id>/<slug>").
  [L7 PROMOTE -- the call is now gated by the device] It returns a record with status "promoted" (or "noop" = already on master, not a failure). A refusal is an error whose message starts with a stable code:
    * PAUSED, LOCKED, BREAKER_OPEN -> normal outcome, not a failure: end with "NO_ACTION: <code>". Don't retry in a loop.
    * MASTER_MOVED -> `git fetch origin master && git rebase origin/master`, push, call promote_from_github ONCE more.
    * FETCH -> push the branch again and retry once; if it fails again, stop and report.
    * SENSOR -> you deleted or skipped a test, lowered a threshold, or touched a protected path (.outer_loop/, CI workflow files). If that was your own change, undo it, push, promote once more.
    * VERIFY_FAILED / VERIFY_REQUIRED -> `make test` failed, collected zero tests, or doesn't exist. If the cause is your own change, fix it (or add a real test target), push, promote once more.
  If a second attempt is refused too, call observation_log(project_id, summary="PROMOTE_REFUSED: <code> -- <message>") and stop driving this project for this firing. NEVER delete, skip or weaken a test, lower a threshold, or edit protected paths to get past a refusal.
  [/L7 PROMOTE]
- Confirm it landed: read_worktree_file(project_id, kind="workspace", path=<a file you changed>).
- Run run_make_target(project_id, kind="workspace", target="test"). If it fails, that's a real regression already on master -- observation_log what broke and stop; don't attempt to revert.
- If a criterion is genuinely ambiguous or you hit something you can't resolve, don't guess: stop and say why in your final report.

ESCALATION logging -- before ending, if you hit something outside your capability or knowledge that isn't an ordinary task failure or the GitHub-access block (a missing tool/MCP capability, a domain that needs a research pass, a missing best-practice/skill reference, any other capability gap), call observation_log(project_id, summary="ESCALATION: <what's missing> -- <why> -- <what would resolve it>") so it reaches the daily ops digest.

When every task spec for this firing is landed and tested, or you stopped early (STEP 2.5, a refusal, a regression), end the session with a short report: project_id, task_spec_id(s), terminal status of each. Don't move on to a second project in the same firing.
