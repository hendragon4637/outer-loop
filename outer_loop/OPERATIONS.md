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
