# Claude Desktop Project prompts (Level 7 versions)

Paste the text **below the `--- PASTE FROM HERE ---` line** of each file into the
matching Claude Desktop Project's custom instructions. Keep your old text somewhere
first so you can roll back. Apply after PR #3 is merged and the worker is running.

| File | Replaces the Project |
| --- | --- |
| `new_project.md` | outer-loop-cd-new-project |
| `existing_project.md` | outer-loop-cd-existing-project |
| `audit_review.md` | outer-loop-cd-audit-review |

What changed against your previous prompts (each block is marked `[L7 ...]` so it is easy to find):

* **Preflight** (all): stale-catch-up guard, `rails_snapshot` PAUSE/budget check, ignore `_`-prefixed projects, per-project `admit`.
* **new_project / existing_project**: `promote_from_github` is now gated, so the prompt says what each refusal code means and what the session may and may not do about it; ESCALATION logging (new_project lacked it); category rotation (new_project lacked it, the scheduled version had it).
* **audit_review**: rewritten around commit-before-reveal. Your verdict is committed before the judge's is shown, so the label counts as `blind`; the weekly sampler (`audit_sample_draw`) is the main flow, the fresh live review is the second. Reviews are recorded with `commit_id` and `draw_id`, and lesson outcomes with `audit_id` + `criterion`.
