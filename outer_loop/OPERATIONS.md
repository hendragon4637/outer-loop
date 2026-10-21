# outer_loop — operating it at Level 7 (Gate 4 runbook)

This is the operator's runbook for the Gate 0–3 patches. It separates what the
code **proves** (scenarios 21–25, no LLM, no device) from what only **your
device** can prove. Nothing below has been run against a live Desktop session.

## 0. What is proven where

| Claim in the plan's "done" list | Proven by code here | Still needs your device |
|---|---|---|
| Every rail trips when deliberately tripped | scenario 21 (PAUSE, lock, WIP, dedup, breaker, budget, wall-clock) | systemd limits/network allow-list on the real host (only unit arguments are tested) |
| Hold-out kappa ≥ 0.6 in three consecutive rounds | scenario 22: metrics, splits, labels, replay protocol, round counting with a scripted judge | the live Desktop judge actually clearing the bar on **your** labelled goldens (placeholders: TPR/TNR floors, unknown cap, n_min) |
| A lesson measurably improves a held-out score; a bad lesson is rejected | scenario 23: good accepted, bad rejected for REGRESSION, useless rejected as NO_FIX, dream → gate → human merge | the live judge reacting to real lessons; the five starter lessons are drafted generics, not from your observation log |
| Unattended runs stay within budget for two weeks | scenario 25: 14 simulated days through the real rails + manager | two real weeks; check with `scripts/fortnight_report.py` |
| Morning review fits a fixed time box | queue is capped and ranked (scenario 24) | you timing yourself |
| One action pauses everything | `outer-loop rails pause` / MCP `rails_pause`; scenarios 21, 24, 25 | that every scheduled prompt honours it (patches in `scheduler_prompt_patches.md` — **not applied live**) |

## 1. One-action stop

```
outer-loop rails pause "why"      # or the MCP tool rails_pause
outer-loop rails resume
```
PAUSE blocks every new run, draft-to-run and audit start. In-flight runs finish
(or hit the wall-clock cap). The manager may also write PAUSE itself when the
daily budget is spent; you resume it. In the 14-day simulation that was a
resume nearly every other morning — if that is too noisy in practice, change
`BUDGET_CAP` → unattended `class` to `propose` in `playbooks/alert_catalogue.json`
(the budget rail already refuses new runs on its own).

## 2. First-day setup, in this order

1. `cp outer_loop/env.gates.example .env` and set what is marked **PLACEHOLDER**
   deliberately: judge floors, unknown cap, `OUTER_LOOP_DREAM_MIN_SIGNALS`,
   `OUTER_LOOP_DEFAULT_DATA_CLASS`, `OUTER_LOOP_ZERO_RETENTION_MODELS` (the plan's
   four "zero-retention" names are **unverified** — verify before listing any).
2. `outer-loop lessons migrate-global` — one commit moving the global policy tier
   into the `_policy` repo (idempotent; the old directory is parked as
   `global.migrated`).
3. Tag projects: `outer-loop lessons set-domain <project> web-ui` so global `web-ui`
   lessons fire only for projects of that artifact type.
4. `outer-loop lessons seed-starters <project>` — five **candidate** web-ui lessons.
   They reach no judge until activated. Replace/extend them from your real
   observation log; then `outer-loop lessons set - <entry_id> active` (or run them
   through the benefit gate).
5. Gate 1 data: `outer-loop judge assign-splits <project>`, label goldens
   (`judge label …`, second rater, adjudicator), `judge stats` for the 20 → 40
   milestones, `judge prompt` to see the pinned judge prompt.
6. `python -m outer_loop.scripts.sync_playbooks --apply` to put the five playbooks in
   `~/.claude/scheduled-tasks/`, then create the tasks in §4 and press **Run now**
   once for each (approve prompts; avoid tools marked requiresUserInteraction).

## 3. The weekly loop

| Step | Who | Command / tool | Stops when |
|---|---|---|---|
| Calibration round | Desktop judge sessions | `judge replay-prepare --split test` then sessions run `calibrate` (Mode A) one task each; `judge replay-score`; `judge rounds` | three consecutive passing test rounds = Gate 1 exit |
| Round failed | manager | `JUDGE_BELOW_BAR` → `freeze_lessons` (executes even unattended) | you read the failed gate line; `outer-loop lessons unfreeze` when fixed |
| Dream | Desktop (signal-triggered) | `dream` playbook: `dream_prepare` → `dream_submit` | `NO_ACTION` is the normal outcome |
| Benefit gate | judge sessions | `lessons dream-gate <p> <key>` (select) → grade both replays → `--conclude` → `--final` (test) → `--conclude --final` | any REGRESSION / NO_FIX / TARGET_NOT_FIXED → branch discarded, rule remembered |
| Approval | **you** | `lessons dream-approve <p> <key> --approved-by <you>` | only a named human merges |
| Curriculum | Desktop | `lessons curriculum <p>` → 3–5 artifacts to find and label | you label them |
| Entropy (monthly) | you / system | `lessons entropy <p>` then `--apply` | duplicates/contradictions are reported, never auto-merged |

Split discipline: `train` is the only split a lesson may come from or be
retrieved against; `select` chooses between candidates; `test` is touched only
for a Gate 1 round or the final accept of a lesson that already passed `select`.

## 4. Scheduled tasks to create (not created by the patches)

| Task | Cadence (suggested) | Prompt | Permission mode |
|---|---|---|---|
| heartbeat | hourly | "Follow the `operate-outer-loop` skill. Mode: assisted." (add `pilot=[<name>]` and mode unattended only after §5) | default, then Run now once |
| morning-review | weekdays, before you start | "Follow the `morning-review` skill." | default |
| calibration-round | weekly | "Follow the `calibrate` skill, Mode B." | default |
| dream | weekly | "Follow the `dream` skill." | default |
| curriculum | weekly | "Call `curriculum_propose` for each project with a golden set and list the targets." | default |
| ops-digest, audit-cycle, forward cycles | existing | apply `scheduler_prompt_patches.md` A–D | unchanged |

Desktop behaviour to design around (from the docs the plan cites; unverified
here): a task skipped while the computer sleeps gets one catch-up run, so every
prompt carries a catch-up guard; a task whose previous run is still going is
skipped; hooks may not fire in Desktop sessions, so the evidence gate lives in the
run graph (`graph.py` verify node), not in a Stop hook.

## 5. Going from assisted to unattended

Assisted is the default: the manager only proposes. Move **one pilot project** to
unattended only when all hold: rails green for a week in assisted mode, a
passing Gate 1 round, `outer-loop manager plan --mode unattended --pilot <p>`
shows only actions you would have approved, and you have read
`alert_catalogue.md`. In unattended mode a tripped rail turns an action into a
proposal and says why (`downgraded_by`); pausing and freezing never wait.

## 6. The real two-week trial

Run unattended on the pilot for 14 days, then:

```
python -m outer_loop.scripts.fortnight_report --base-dir <base> --days 14
```
It exits 1 on any day over the **hard** runs/day limit or a stale heartbeat, and
warns on harness-seconds/token overshoot. Finding from the simulation: harness
seconds and tokens are charged when a run **ends** but checked when one
**starts**, so they are soft caps that can overshoot by about `WIP_CAP × one run`;
only runs/day is hard.

## 7. Known gaps (do not rely on these)

* systemd network allow-list and MemoryMax/TasksMax/RuntimeMaxSec were never
  executed (no systemd in the build container); only the generated arguments are tested.
* `make install/test/run` are sandboxed only when `OUTER_LOOP_SANDBOX_MAKE=1`.
* A project's `.env` is copied into audit worktrees (the grading agent can read it).
* The live judge, the scheduler prompts, and the contents of your policy store
  were not seen or changed by these patches.
* Judge-lesson injection into the promptfoo path is off until
  `OUTER_LOOP_INJECT_LESSONS=1`; the Desktop judge reads lessons through
  `policy_lessons_for_judge` regardless (active lessons only).
* Golden *examples* (few-shot) are not yet injected anywhere; only lessons are.

## 8. Level 7 custody (branch `feat/level7-custody`)

Proven by scenarios 26 and 27 (no LLM, no device). All switches default **ON**;
see `env.gates.example` ("Level 7 custody") for every flag and knob.

**Run the worker** (jobs survive a Desktop/MCP restart only while a worker is alive;
without one the MCP server falls back to a thread and says so in the tool result):

* **Default:** systemd user service on the AI device that runs the MCP server (Desktop reaches
  it over SSH, so the worker must live on that host) — `deploy/systemd/outer-loop-worker.service` (edit the paths), then `loginctl enable-linger "$USER"` and
  `systemctl --user enable --now outer-loop-worker.service`.
* Fallback only: docker compose — `deploy/docker/docker-compose.worker.yml` (mount the same base dir).
* Optional tier 0 (no model): `outer-loop-tier0.timer` reaps leases, refreshes the rails
  heartbeat and writes `.rails/tier0.json` with `needs_model`.

The worker, the MCP server and the CLI must share one base dir on **local disk**
(SQLite WAL does not work over NFS). Check `rails_snapshot` → `durable_jobs`.

**Promotion** is no longer a blind merge: `promote_from_github` checks PAUSE/lock/breaker,
pins the commit, runs deterministic diff sensors, runs `make test` on a clean worktree at
master with the candidate merged, then fast-forwards master (refused as `MASTER_MOVED` if
master advanced). Projects without a `make test` target are refused unless
`OUTER_LOOP_PROMOTE_VERIFY_REQUIRED=0`. History: MCP `promotion_history`.

**Weekly review (≈30 min)**: `audit_sample_draw` → for blind items `audit_commit_verdict`
first, then `audit_sample_reveal` → `findings_review_audit(commit_id, draw_id)` →
`golden_capture_from_review_audit` → `policy_record_outcome(audit_id, criterion)`.
Only blind labels count toward the authority ladder. `authority_evaluate` shows the
level, evidence and why; a false pass in the random PASS slice, a CUSUM alarm or a changed
judge fingerprint (model + prompt version + policy snapshot) demotes automatically.
`authority_decide` is the one call a scheduled session makes before acting on a verdict;
money out, new external recipients, legal commitments, credentials, deletion and public
posting always go to the owner.

**Not proven here**: systemd/docker on your host, the real Desktop sessions calling the new
tools (the Project and scheduled-task prompts must be updated — see the implementation plan),
and the estimates' usefulness before you have a few weeks of blind labels.

## 9. Seeding, calibration projects and self-approval (branch `feat/judge-seeding-validation`)

Proven by scenarios 28–30 (no LLM, no device). All switches default **ON**; knobs are in
`env.gates.example` ("Seeding, calibration and self-approval").

**What this adds.** A way to exercise the whole learning loop (golden set → judge replay →
dream → benefit gate → approval → global lessons) without waiting for your weekly blind
labels, and a way to seed the judge with *your* knowledge by interview.

* **Calibration projects** are named `_calibration-<domain>` (one per domain, tagged with that
  domain). Their golden cases come from an interview (`provenance: interview`) or the simulator
  (`provenance: synthetic`). They feed the dream and the benefit gate **only**. The authority
  ladder and Gate 1 count blind human labels and nothing else (`blind_pairs`), and the owner's
  label queue skips them.
* **Seed lessons** (`policy_seed_lessons`, or `lessons_seed_starters`) are global,
  domain-scoped, **probationary and tighten-only**, screened for instructions and for
  loosening wording ("ignore", "tolerate", "minor ... acceptable", ...). They are candidates
  until you confirm them in the interview readback; a candidate never reaches a judge.
* **Seed inbox**: `golden_case_create(artifact_paths=...)` reads only from `<base>/seed_inbox`
  (`OUTER_LOOP_SEED_INBOX`), so a tool argument can never copy an arbitrary server file into a repo
  a judge can read. Put images, video, audio and PDFs there first.
* **Label locations are unreadable** in calibration projects: `list_worktree_files` /
  `read_worktree_file` refuse `.outer_loop` and `.git` for `kind='workspace'`, so a replaying
  judge can read a case's artifact (`cases/<id>/`) but not the reference labels beside it.
* **Work queue**: `calibration_work` (MCP) lists the next concrete actions across the
  `_calibration-*` projects (grade, conclude, start gate, approve, re-measure, dream). The two
  scheduled prompts in `desktop_projects/` each do the first action of their own kind and stop.
* **Domains** (`docs`, `research-brief`, `data-dashboard`, `web-ui`, `video`, `audio`,
  `company-ops`) decide which projects receive a global lesson. An untagged project receives
  none. `calibration_projects_init` (CLI `domains init-calibration`) creates all `_calibration-<domain>` projects at once; `domains_suggest` proposes tags from names and files; `domains_apply` writes them after you confirm the mapping. Nothing is tagged without you.
* **Simulator**: `sim_seed_calibration(worlds=4 --heldout bad_dependency` builds
  `_calibration-company-ops` from a simulated agency business (ledger, report, approved parties,
  approvals, cash plan) with six planted fault families. An independent checker recomputes every
  verdict from the files, so the labels are exact. Planted faults are easier than natural ones:
  treat the resulting accuracy as a floor, not a measure of real-world quality.
* **Self-approval** (`dream_finalize_auto`, actor `desktop-auto`): a fresh Desktop session may
  approve and merge a dream that passed its select and test gates, only if every lesson is
  tighten-only, nothing is retired, the test gate fixed ≥ `OUTER_LOOP_AUTO_APPROVE_MIN_FIXED`
  items with 0 regressions, the approver session differs from the proposer's, lessons are not
  frozen, auto-approval is not paused, and fewer than `OUTER_LOOP_AUTO_APPROVE_PER_WEEK` lessons
  were approved in 7 days. A judge demotion pauses it until you run `lessons_auto_resume` (human_confirmed + your name).
  In a calibration project one passed **test-split** gate is enough to copy the lesson to the
  global tier (still probationary, still domain-scoped); every other project needs accepted
  gates in two projects. You can veto this single-project waiver with
  `OUTER_LOOP_CALIB_SINGLE_PROJECT_PROMOTE=0` or switch promotion off with
  `OUTER_LOOP_AUTO_PROMOTE_GLOBAL=0`.

**Cost (my arithmetic, not measured).** A replay is one Desktop session per (item, trial). A
calibration set of 4 simulated worlds has 168 entries (train 72 / select 36 / test 60). A gate
runs two arms, so about 72 sessions for the select phase and 120 for the test phase at 1 trial;
three trials triple that. Start with `OUTER_LOOP_GATE_TRIALS=1`. One trial removes the gate's
noise floor (an item the baseline judge answers inconsistently cannot be detected), which is
why auto-approval separately requires ≥ 2 fixed items and 0 regressions. Measure real session
counts per week under your plan before raising the trial count.

**Your weekly 30 minutes now also contains** `lessons_auto_digest` (what Desktop approved,
with each lesson's status): read it, `lessons_revert` anything you dislike. Reverted lessons stop
counting toward the weekly cap. Nothing the digest shows has been audited by a blind human label
unless it appears in your sample.

**Not proven here**: real Desktop sessions following the Project and scheduled-task prompts;
that a live Claude judge reacts to lessons the way the scripted stand-in does; whether
`desktop-auto` lessons drift the judge (watch the digest and the authority ladder for
demotions); video and audio judging (depends on what Desktop can open in a replay session);
the loosening screen is a regex heuristic, not a guarantee.


## 10. Everything the CLI does, over MCP (branch `feat/mcp-cli-parity`)

Proven by scenario 31. Claude Desktop, as principal agent, can now call a tool for **every** CLI
command (90 of 90; scenario 31 fails if a CLI command is added without a tool). The CLI stays
as a fallback and for scripts; you no longer need it for routine work.

**Human-only controls.** Some actions change what the judge believes or lets Desktop act alone:
`dream_approve`, `lessons_set_status` (activate/retire), `lessons_add(activate=true | locked=true)`,
`lessons_gate_decide(apply=true)`, `lessons_entropy_sweep(apply=true)`, `lessons_unfreeze`,
`lessons_auto_resume`, `judge_prompt_register`, `lessons_seed_starters(activate=true)`.
Over MCP each needs `human_confirmed=true` **and** `approved_by` set to a person's name
(machine-like names such as claude, dream, owner, me, agent are refused). `lessons_freeze` is
the safe direction and needs nothing. Every attempt, allowed or refused, is appended to
`<base>/.rails/human_actions.jsonl` with `via=mcp` and shown in `lessons_auto_digest` under
`human_actions_via_mcp`.

**What this guard is not.** It is a speed bump and a record, not a lock: a Desktop session that
sets `human_confirmed=true` without asking you cannot be stopped by the server. Your protection
is reading `human_actions_via_mcp` in the weekly review and the prompts that tell sessions never
to set the flag themselves. If you want the old behaviour (these actions only from the CLI on the
AI device), set `OUTER_LOOP_MCP_HUMAN_CONTROLS=0`.

**New tools** (no CLI-only gaps left): `rails_check_model`, `judge_replay_status`,
`judge_prompt_register`, `northstar_audit_list`, `manager_fixtures`, `lessons_list`,
`lessons_migrate_global`, `lessons_seed_starters`, `lessons_add`, `lessons_set_status`,
`lessons_gate_prepare`, `lessons_gate_decide`, `lessons_entropy_sweep`, `lessons_freeze`,
`lessons_unfreeze`, `dream_approve`, `sim_seed_calibration`, `domains_suggest`, `domains_apply`,
`calibration_projects_init`.

## 11. Multi-domain projects and the extra domains (branch `feat/multi-domain-tags`)

Proven by scenario 32. A project can carry several domain tags, for example a budget app is
`web-ui` + `finance` + `code`. A global lesson (which has exactly one domain) reaches a project
when **any** of the project's tags matches. The first tag is the primary one (used where a single
domain is still needed: the dream packet's `domain`, and the domain a lesson learned inside a
project gets when it is later promoted). Old single-tag files read as a one-item list.

* **New domains** (alongside docs, research-brief, data-dashboard, web-ui, video, audio,
  company-ops): `code` (the generated repo), `gaming`, `finance`, `health`, `security`,
  `learning`, `dev-tools`, `planning-time`. `calibration_projects_init` now creates 15
  `_calibration-<domain>` projects; the Seed Interview modules file has a section for each.
* **Tagging**: `policy_set_domain(project_id, domains=[...])` replaces a project's tags (at most
  8). `domains_apply` takes a string or a list per project, validates every entry before writing
  any, and **skips projects that already have the tags**, so repeating a call that timed out is
  cheap (one git commit per project makes a 60-project apply slower than the 60 s tool wait).
* **Suggestions**: `domains_suggest` still gives `suggested` (one primary artifact domain) and now
  also `suggested_all`: subject domains found by keyword plus `code` for every project. It is a
  proposal; nothing is tagged until you confirm.
* **Limit**: a lesson learned in a multi-domain project is stored under the primary domain only.
  Interview lessons are not affected (you choose their domain).

### 11b. Adding a domain needs no code (branch `feat/domain-registry`)

Proven by scenario 33. Tagging and lessons already accept any slug (`^[a-z0-9][a-z0-9-]{1,39}$`);
the list of domains only decides the default for `calibration_projects_init` and what
`domains_suggest` can propose. That list is now `built-in domains` + `<base>/domains.json`.

* **Add one**: `domains_add(domain, keywords=[...])` (CLI `domains add`), once, on the device.
  It writes `<base>/domains.json`, creates `_calibration-<domain>`, and is idempotent (keywords
  merge). `domains_list` shows what is registered. Then write its interview module and use it.
* **Fail-safe**: a corrupt `domains.json` or a bad entry is skipped; the built-in domains are
  never removed.
* Not guarded as a human-only control: a name and some keywords loosen nothing.
* Still code: only the built-in tuple `KNOWN_DOMAINS` and the built-in keyword tables in
  `domain_suggest.py` (they remain the defaults).
