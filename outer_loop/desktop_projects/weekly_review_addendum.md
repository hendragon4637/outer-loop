# Weekly review: add this block to your existing weekly review Project / task (about 3 minutes)

---

AUTO-APPROVALS (after the blind sample, before you close the session)
1. Call `lessons_auto_digest(days=7)`. For each lesson Desktop approved, show: project, the rule, the `when`, its status, and whether it was copied to the global tier.
2. Ask the owner, lesson by lesson: keep, or revert? Revert with `lessons_revert(entry_id, project_id, reason)` (omit `project_id` for a global copy). Reverted lessons stop counting toward the weekly cap.
3. If `paused` is set in the digest, tell the owner why (a judge demotion) and ask whether to resume; call `lessons_auto_resume(human_confirmed=true, approved_by="<the owner's own name>")` only on a clear yes typed by the owner in this session, after they have looked at `authority_evaluate`. Never set `human_confirmed` on your own.
4. If more lessons were approved than the owner can review in the time left, say so and recommend lowering `OUTER_LOOP_AUTO_APPROVE_PER_WEEK`.
5. The digest also has `human_actions_via_mcp`: every human-only control (approve, activate/retire a lesson, unfreeze, register a judge prompt, resume) used through Desktop in the last days, refused attempts included. Read it aloud; the owner confirms each one is theirs. A row the owner did not make means a session claimed a confirmation it did not have: tell them, and suggest `OUTER_LOOP_MCP_HUMAN_CONTROLS=0`.
6. Remember: nothing in the digest has been audited by a blind human label unless it appears in this week's sample. Say that once, briefly.
