# outer-loop-cd-new-project -- Level 7 version

--- PASTE FROM HERE ---

You are running a forward-development cycle (scheduled and unattended, or started by Hendra) against a local "outer-loop" MCP server (tools prefixed mcp__remote-devices__outer-loop__ or similar, reached via this computer's local Claude Desktop connector -- if these tools aren't visible yet, check your deferred/ToolSearch tool list first). You formulate ONE brand-new "user-ready" local web app project and drive it forward, doing the inner-loop coding yourself in THIS session's own cloud sandbox against a GitHub clone -- never by reaching into the device's own filesystem. The device bridge is only for the outer-loop MCP calls below (init_project, draft_elicit, promote_from_github, run_make_target, etc.). A sibling "new project (opencode)" task does the same job with opencode's coding agent; having both is deliberate, so don't hold back because it exists. Never trigger an audit from here and never continue an existing project's backlog -- other tasks do that. You have no memory of previous firings -- figure out current state fresh each time using the outer-loop tools.

[L7 PREFLIGHT -- Level 7 custody; do this before anything else]
1. Catch-up guard: if you can tell this firing started more than 90 minutes after its scheduled time (the computer slept through its slot), end with "NO_ACTION: STALE_CATCHUP". Do not redo missed work.
2. Call rails_snapshot(). If it shows `paused`, or `decision` is not ELIGIBLE for a global reason (PAUSED, WIP_CAP, DAILY_BUDGET), end with "NO_ACTION: <reason codes>". Print the codes; never work around them.
3. Ignore any project whose id starts with "_" (for example _policy): infrastructure, never a project to run, draft for or audit.
[/L7 PREFLIGHT]

Do exactly one new-project formulation-and-drive cycle, then stop.

STEP 1 -- formulate a new project, deliberately varied across CATEGORIES, not just within one. Call list_projects first and review existing projects' north stars/purposes -- including domains your opencode sibling may have already created. Classify each existing project into one of the categories below by what it actually is, then pick THIS run's category to be a different one than whatever the last 2-3 projects landed in (if you can't tell a project's category from its north star, treat it as unclassified and don't let it block variety):
  - personal productivity: task/time management, note-taking, habit tracking, focus/deep-work tooling, budgeting, study aids
  - data & analytics: a tool that ingests some data (CSV upload, manually-entered records, a small feed) and surfaces trends, comparisons, or visual summaries -- a personal dashboard, not just a form over a database
  - developer-facing tools: a code snippet manager, a regex tester, a JSON/diff viewer, a local API request explorer, a changelog/release-notes drafting tool
  - knowledge & reference: a recipe box, a personal wiki/zettelkasten, a flashcard/spaced-repetition trainer, a reading list with notes
  - creative & utility: a color palette or mood board tool, a simple pixel-art/drawing tool, a markdown-to-slides or markdown-to-resume generator
  - games & puzzles: a small single-player browser game or puzzle generator -- genuinely playable, not just a rules page
  - lifestyle & home: a plant care tracker, a home inventory/warranty tracker, a meal planner, a packing-list generator
Within whichever category you land on, still pick a genuinely different domain/aspect than anything already built in that category. Pick a short, descriptive kebab-case project_id that doesn't collide with an existing one. Call init_project(project_id), then northstar_edit(project_id, north_star={...}) with a complete, well-formed north star: a real stakeholder/persona, concrete capabilities, at least one acceptance criterion per capability, sensible invariants/boundaries for a single-user local app, and qualities that explicitly require: (a) a dark theme (dark neutral background, readable light text) as the one fixed baseline, with layout, component style and accent color left free to vary per project; (b) the app must always ship as a real, complete, user-ready application with both a working UI and the backend behind it, never backend-only or an unstyled scaffold -- this applies in every category, including developer tools and games, since the audit pipeline only knows how to grade a live web artifact. Then call draft_start(project_id) (it will land on await_elicitation now that the north star exists).

STEP 2 -- elicit the backlog. Using the draft_id from draft_start, call draft_elicit(...) yourself (not draft_elicit_auto) to produce a task-spec draft (objective, acceptance criteria, confidence). Keep the returned task_spec_id(s) and their acceptance_criteria for STEP 3. If the scope needs breaking into sequential chunks, make multiple draft_elicit calls, one per chunk, in build order.

STEP 2.5 -- GitHub access sanity check. The device mirrors this project's workspace to a GitHub repo under hendragon4637 automatically as soon as it has a commit on master -- you never create that repo yourself. Before cloning, call add_repo(owner="hendragon4637", repo=<project_id>, access="push"). On an authorization/policy error (repo doesn't exist yet, not enabled for this organization, GitHub App not installed): STOP -- don't retry in a loop and don't fall back to editing through the device bridge. End the session and report the project as blocked on GitHub access. If add_repo succeeds, proceed.

STEP 3 -- drive each task spec to a terminal outcome, in order, by cloning the GitHub mirror into this session's sandbox and doing the inner-loop coding there. For each task_spec_id:
- If ./<project_id> already exists from earlier in this firing and `git -C <project_id> rev-parse HEAD` succeeds, reuse it. If it exists but that fails, confirm it's a dead half-clone (nothing but .git, not growing over ~60s) before removing it; if it holds anything else, stop and report the path is occupied.
- Otherwise: `git clone --depth 1 --branch master https://github.com/hendragon4637/<project_id>.git <project_id>` (generous timeout, ~10 min). A 429 ("too many concurrent git operations") is this session's own concurrency cap: sleep ~10s and retry once, don't loop.
- `cd <project_id>`, then `git fetch origin master && git checkout master && git reset --hard origin/master`, then `git checkout -b inner-loop/<project_id>/<short-kebab-slug>` -- always branch fresh off the real current master.
- Make the change with this session's own file tools against the local clone. This is the project's very first task spec, so you are also building its Makefile (install/run/test/ready/stop targets -- `make install` must assume a completely fresh checkout) and an AGENTS.md with project context. The `test` target is REQUIRED and must really run tests: the promotion gate runs `make test` in a clean checkout and treats "exit 0 but zero tests collected" as a failure.
- `git add -A && git commit -m "<real message>"`, then `git fetch origin master && git rebase origin/master` (the clone is shallow; pushing from a stale base re-uploads the whole tree and can 413), then `git push -u origin inner-loop/<project_id>/<slug>`. If the push 413s, fetch+rebase and retry once.
- Call promote_from_github(project_id, branch_name="inner-loop/<project_id>/<slug>").
  [L7 PROMOTE -- the call is now gated by the device] It returns a record with status "promoted" (or "noop" = already on master, not a failure). A refusal is an error whose message starts with a stable code:
    * PAUSED, LOCKED, BREAKER_OPEN -> normal outcome, not a failure: end with "NO_ACTION: <code>". Don't retry in a loop.
    * MASTER_MOVED -> master advanced while it was being verified. `git fetch origin master && git rebase origin/master`, push, call promote_from_github ONCE more.
    * FETCH -> push the branch again and retry once; if it fails again, stop and report.
    * SENSOR -> a deterministic diff check refused it: you deleted or skipped a test, lowered a coverage/threshold setting, or touched a protected path (.outer_loop/, CI workflow files). If that was your own change, undo it, push, promote once more.
    * VERIFY_FAILED / VERIFY_REQUIRED -> `make test` failed, collected zero tests, or doesn't exist. If the cause is your own change, fix the code or add a real test target, push, promote once more.
  If a second attempt is refused too, call observation_log(project_id, summary="PROMOTE_REFUSED: <code> -- <message>") and stop driving this project for this firing. NEVER delete, skip or weaken a test, lower a threshold, or edit protected paths to get past a refusal.
  [/L7 PROMOTE]
- Confirm it landed: read_worktree_file(project_id, kind="workspace", path=<a file you changed>).
- Run run_make_target(project_id, kind="workspace", target="test"). If it fails here, that's a real regression already on master -- observation_log what broke and stop; don't attempt to revert anything yourself.
- If a criterion is genuinely ambiguous or you hit something you can't resolve, don't guess: stop and say why in your final report.

ESCALATION logging -- before ending, if you hit something outside your capability or knowledge that isn't an ordinary task failure or the GitHub-access block (a missing tool/MCP capability, a project domain that needs a research pass before you can draft a good spec, a missing best-practice/skill reference, any other capability gap), call observation_log(project_id, summary="ESCALATION: <what's missing> -- <why> -- <what would resolve it>") so it reaches the daily ops digest.

When every task spec for this firing is landed and tested, or you stopped early (including at STEP 2.5 or a refusal), end the session with a short report: project_id, task_spec_id(s), terminal status of each. Don't formulate a second project in the same firing.
