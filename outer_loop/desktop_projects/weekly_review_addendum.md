# Weekly review: add this block to your existing weekly review Project / task (about 3 minutes)

---

AUTO-APPROVALS (after the blind sample, before you close the session)
1. Call `lessons_auto_digest(days=7)`. For each lesson Desktop approved, show: project, the rule, the `when`, its status, and whether it was copied to the global tier.
2. Ask the owner, lesson by lesson: keep, or revert? Revert with `lessons_revert(entry_id, project_id, reason)` (omit `project_id` for a global copy). Reverted lessons stop counting toward the weekly cap.
3. If `paused` is set in the digest, tell the owner why (a judge demotion) and ask whether to resume; call `lessons_auto_resume()` only on a clear yes after they have looked at `authority_evaluate`.
4. If more lessons were approved than the owner can review in the time left, say so and recommend lowering `OUTER_LOOP_AUTO_APPROVE_PER_WEEK`.
5. Remember: nothing in the digest has been audited by a blind human label unless it appears in this week's sample. Say that once, briefly.
