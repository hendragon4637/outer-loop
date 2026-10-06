# Evaluation-policy calibration: real-run procedure

What this is: a concrete, copy-pasteable walkthrough of the new
evaluation-policy calibration loop (golden-set shadow replay, the
`evaluation_policy` store, `reasoning_agree`, and the calibration diff/
gate) running against your **real** outer_loop instance -- actual MCP
tool calls and actual `outer-loop` CLI commands, not the fake-evaluator
scenarios this update also ships (`scenario_16_evaluation_policy_
calibration.py`, `scenario_17_e2e_calibration_cycle.py` -- those prove
the code is correct with no credentials; this document is "now do it for
real"). See `outer_loop_golden_set_design.md` and `policy.py` /
`golden_runner.py` / `calibration_diff.py`'s own module docstrings for
the design rationale this procedure is just the operational surface of.

Two interfaces, same underlying calls either way: the `outer-loop` CLI
(run directly on the outer_loop device) and the MCP server's tools
(`mcp_server.py`, reached from a Claude Desktop/Cowork session over
stdio-SSH or the HTTPS connector -- see `outer_loop_mcp_server_README.md`
for how that connection itself is set up). Every step below is shown
both ways.

---

## 0. Deploy this update first

Updating `outer_loop`'s own code is **deliberately not something the MCP
server can do to itself** -- see `mcp_server.py`'s own module docstring
("Updating outer_loop's own code... is out of scope on purpose -- that
stays a separate git+SSH deploy channel"). The new tools
(`golden_run`, `policy_add`, `policy_list`, `policy_retrieve`,
`policy_promote`, `calibration_diff`) and the new parameters on existing
ones (`reasoning_agree` on `findings_review_run`/`findings_review_audit`,
`artifact_ref` on `golden_capture_from_review_run`/
`golden_capture_from_review_audit`) will **not** appear until you:

1. Pull/copy this updated `outer_loop/` package onto the device that
   actually runs it (same `pip install -e .` or equivalent you used
   originally -- `requirements.txt`/`pyproject.toml` are unchanged, no
   new dependency was added).
2. Restart whatever process runs `outer_loop.mcp_server` (systemd unit,
   supervisord, or the `ssh ... python3 -m outer_loop.mcp_server`
   subprocess Claude Desktop launches per the stdio option -- for stdio,
   just restarting Claude Desktop is enough, since it re-launches the
   subprocess fresh).
3. Refresh the MCP tool list in whatever client you're using (in a
   Claude Code/Cowork session, this is the `RefreshMcpTools` tool; in
   Claude Desktop proper, reopening the conversation or toggling the
   connector off/on does the same thing). Until you do, you'll keep
   seeing only the old tool set -- that's expected, not a bug in this
   update.
4. The `outer-loop` CLI needs no separate step beyond step 1 -- it's the
   same process picking up the same updated `cli.py` the next time it's
   invoked.

Nothing about `base_dir`, `checkpoints.db`, `workspace/`, or
`worktrees/` changes shape in this update -- no migration step, no
schema version bump. Existing `FindingReview` records on disk are read
back fine without a `reasoning_agree` key (it defaults to `None`,
meaning "no opinion recorded" -- see `state.FindingReview`'s own
docstring); existing `GoldenCase` files are read back fine without
`reasoning_agree`/`artifact_ref` keys for the same reason.

---

## 1. Review a real audit's findings, capturing `reasoning_agree`

Say `my-project`'s latest north-star audit (`audit-20261001-1`, picked up
from `northstar_audit_status`/`outer-loop northstar audit-status`) came
back with a finding on `ac-tone` that you, reviewing it, think is wrong
-- and a second finding on `ac-empty-state` where the judge's *verdict*
was right but its *reasoning* wasn't (it credited the wrong thing).

**MCP** (tool names below are what appears after step 0's refresh --
today, before that refresh, you'd see these same tools *without* the
`reasoning_agree` parameter):

```
findings_review_audit(
  project_id="my-project", audit_id="audit-20261001-1",
  criterion="ac-tone", human_pass=true, verdict="disagree",
  reviewer="hendra",
  note="reads fine -- judge is over-indexing on short sentences as 'clinical'"
)

findings_review_audit(
  project_id="my-project", audit_id="audit-20261001-1",
  criterion="ac-empty-state", human_pass=true, verdict="agree",
  reasoning_agree=false, reviewer="hendra",
  note="passes, but judge credited a generic placeholder image, not the actual guidance text"
)
```

**CLI**:

```bash
outer-loop findings review-audit my-project audit-20261001-1 ac-tone \
  --human-pass --verdict disagree --reviewer hendra \
  --note "reads fine -- judge is over-indexing on short sentences as 'clinical'"

outer-loop findings review-audit my-project audit-20261001-1 ac-empty-state \
  --human-pass --verdict agree --reasoning-disagree --reviewer hendra \
  --note "passes, but judge credited a generic placeholder image, not the actual guidance text"
```

(`--reasoning-agree`/`--reasoning-disagree` is the typer boolean flag
pair; omit either one entirely to leave `reasoning_agree` as `None`, the
"no opinion" default -- most reviews will do this, same as before this
field existed.)

---

## 2. Capture a golden case from the clean disagreement

Only the `ac-tone` review is eligible -- `ac-empty-state`'s
`verdict="agree"` + `reasoning_agree=false` combination is exactly what
`GoldenCaptureReasoningMismatch` exists to refuse (see `golden.py`'s own
docstring). Attempting it anyway is the right way to confirm the
refusal is live on your deployed server, not just in the test suite:

**MCP**:

```
golden_capture_from_review_audit(
  project_id="my-project", audit_id="audit-20261001-1", criterion="ac-tone"
)
# -> {"path": "...", "golden_case": {...}}

golden_capture_from_review_audit(
  project_id="my-project", audit_id="audit-20261001-1", criterion="ac-empty-state"
)
# -> ValueError: review 'review-...' agrees on verdict but reasoning_agree=False --
#    the judge reached the right answer for a reason the human didn't actually
#    endorse. Refusing to capture this as a golden example...
```

**CLI**:

```bash
outer-loop golden capture-from-review-audit my-project audit-20261001-1 ac-tone
# writes workspace/my-project/.outer_loop/golden/northstar/<case_id>.json

outer-loop golden capture-from-review-audit my-project audit-20261001-1 ac-empty-state
# exits non-zero with the same refusal message
```

If you also want to attach supporting evidence (a screenshot, a
rendered clip) to the captured case, pass `artifact_ref` (MCP: a dict;
CLI: `--artifact-ref '{"kind": "screenshot", "path": "..."}'` as a JSON
string) on the capture call.

---

## 3. Distill the correction into a policy entry

This is the step that actually changes what a *future* audit's judge
sees -- a `lesson` entry, scoped to the `stylistic` classification so it
surfaces for any similarly-shaped criterion, not just `ac-tone` by name:

**MCP**:

```
policy_add(
  project_id="my-project", entry_type="lesson",
  statement="don't fail 'tone' criteria purely for short/direct sentences -- that's not the same as clinical",
  applies_to={"classification": ["stylistic"]},
  derived_from=["review-<the ac-tone review_id from step 1>"]
)
```

**CLI**:

```bash
outer-loop policy add my-project --type lesson --payload '{
  "statement": "don'"'"'t fail '"'"'tone'"'"' criteria purely for short/direct sentences -- that'"'"'s not the same as clinical",
  "applies_to": {"classification": ["stylistic"]},
  "derived_from": ["review-<the ac-tone review_id from step 1>"]
}'
```

(The quoting above is the normal shell-escaping tax of embedding JSON
with apostrophes on a command line -- `--file policy_entry.json` instead
of `--payload` is usually less painful for anything beyond a one-liner;
write the JSON to a file and pass that.)

Confirm it's actually retrievable the way a real audit prompt would see
it (this is the same call `golden_run`'s replay and a real judge prompt
both make internally):

**MCP**: `policy_retrieve(project_id="my-project", classification="stylistic")`
**CLI**: `outer-loop policy retrieve my-project --classification stylistic`

---

## 4. Baseline: shadow-mode replay against the frozen golden set

This runs the **real** evaluator (`evaluation_runner.run_promptfoo_eval`
-- actual `promptfoo`/judge calls, actual API credentials, same ones
your audits already use) against every `GoldenCase` on file, in a
disposable worktree checked out at each case's own `source_commit`.
Nothing here touches any run/audit's real state -- it's pure replay.

**MCP**:

```
golden_run(project_id="my-project", scope="audit")
```

**CLI**:

```bash
outer-loop golden run my-project --scope audit > /tmp/before.json
```

Save this output -- it's your `before` baseline for step 6. Expect to
see the `ac-tone` case's `verdict_agree=false` here (the judge hasn't
been calibrated yet; the policy lesson from step 3 only helps once a
real audit prompt actually retrieves and uses it, which `golden_run`'s
replay doesn't do by itself today -- see the note at the bottom of this
document).

`--case-id <id>` (repeatable) scopes a replay to specific cases instead
of the whole set, useful once your golden set grows past what's
plausibly affected by one change.

---

## 5. Make the change, then replay again

"The change" is whatever you're actually calibrating: a prompt edit to
the audit judge so it reads retrieved policy context before grading (the
part this update deliberately leaves to your judge-prompt integration --
`retrieve_policy` is the call to wire in there), a retrieval-scoping
tweak, or a new/edited policy entry. Once that change is live wherever
your real judge runs:

**MCP**: `golden_run(project_id="my-project", scope="audit")`
**CLI**: `outer-loop golden run my-project --scope audit > /tmp/after.json`

---

## 6. Diff and gate

**MCP**:

```
calibration_diff(before=<the before.json object>, after=<the after.json object>)
```

(The MCP tool takes the two report objects directly as arguments --
paste `before.json`'s/`after.json`'s parsed JSON in, or have your client
read the files and pass their contents.)

**CLI**:

```bash
outer-loop calibration diff --before /tmp/before.json --after /tmp/after.json
```

Read `"accepted"` in the result: `true` only when `"regressed"` is empty
**and** `"fixed"` is non-empty. A change that fixes nothing is rejected
(no reason to prefer it over the status quo); a change that regresses
even one previously-agreeing case is rejected outright, regardless of
how many other cases it also fixed -- this is deliberately a per-case
check, not "did the aggregate kappa go up" (an aggregate can stay flat,
or even improve, while one case quietly regresses and an unrelated case
happens to improve at the same time -- see `calibration_diff.compute_
calibration_diff`'s own docstring). If `"accepted": false`, read
`"regressed"` for exactly which `(case_id, acceptance_criterion_id)`
pairs got worse before deciding whether to revert or keep iterating.

---

## 7. Promote a strong policy entry to global scope (optional)

Once a `lesson` or `golden_example` has proven useful across more than
one project (or you're confident it's broadly applicable, not just
`my-project`-specific):

**MCP**: `policy_promote(project_id="my-project", entry_id="policy-...")`
**CLI**: `outer-loop policy promote my-project policy-...`

This copies the entry to `<base_dir>/evaluation_policy/global/` (not
git-backed -- `base_dir` itself isn't a single git repo; see `policy.py`'s
module docstring) with a new `entry_id` and `promoted_from` pointing back
at the original, which stays exactly where it was -- promotion never
removes the project-scoped copy.

---

## One honest gap worth knowing about

`golden_run`'s replay and `policy_retrieve` are both real and wired
correctly end to end (scenario 17 proves the composition), but neither
one **automatically** feeds retrieved policy into your actual judge
prompt -- that integration point (reading `policy.retrieve_policy`'s
result into the audit/evaluation-plan harness prompt before it grades a
criterion) is the one piece of plumbing this update deliberately leaves
for you to wire into whichever judge prompt you're running, since that
prompt lives outside this package (the north-star/evaluation-plan
harness prompts, `.md` files this package ships but doesn't execute
itself). Until that wiring is in place, a `golden_run` replay reflects
your evaluator's behavior with *whatever policy context it already
reads on its own* -- which may be none. This is the same shape of gap
`reasoning_agree` has on the opposite side: this package tracks and
gates on it, but doesn't manufacture it -- a human still has to form
that opinion.
