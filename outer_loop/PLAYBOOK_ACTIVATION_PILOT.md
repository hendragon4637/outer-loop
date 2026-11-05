# Human-Guided Playbook Activation v1 — isolated pilot

This branch is based on master `6fb6c7d`, **not** draft PR #42. No
production change or new orchestrator is required.

## Intended sequence

1. Claude retrieves the versioned Principal playbook and dependency catalog.
2. Claude selects a lead domain, **one** primary methodology and the minimum
   required capabilities. It independently checks client availability and
   returns the actual slash command offered by its installed Claude UI.
   **Never invent `/bmad` or `/mattpocock` if not registered.**
3. Claude calls `playbook_activation_propose` with real, client-attested
   placement observations, a command-discovery evidence reference, and
   rationale. This step checks placement-manifest consistency but does not
   authenticate the actual client probe.
4. The Principal shows the exact proposal, command and proposal SHA to the
   human. Only after an **explicit human instruction** does it call
   `playbook_activation_approve` with a matching SHA and command. Approval
   uses the factory's existing human-controls audit trail.
5. The human actually selects the slash command in Claude Desktop (or another
   supported client), **as a separate explicit human action**. Only afterward
   the Principal calls `playbook_activation_record_invocation` to record a
   client trace reference. This is an *attestation*, not independent telemetry.
6. When `OUTER_LOOP_REQUIRE_PLAYBOOK_ACTIVATION=1`, `graph.start_run`
   refuses before any worktree/lock if a task lacks a matching approved,
   activated record or the backlog/playbook sources have changed.
7. Continue the existing Inner/Outer Loop. Playbook/Skill invocation quality
   and artifact quality remain separate evaluation criteria.

## Safety and compatibility

- Default enforcement is OFF to avoid breaking sealed legacy scenarios.
- Enable only on an isolated test factory; do not set production flags yet.
- Records live under `<base>/.rails/activations/<project>/<task>.json`, not
  in the project worktree. The approval is task-specific and source-hashed.
- The slash command must be discovered in the real Claude client. A text
  message containing '/command' is **not** proof that the Skill was invoked.
- The module does not install Skills/plugins, run MCP commands, or invoke a
  Skill. It does not override Claude UI permission behavior.
- Factory MCP currently shares an authority token: `human_confirmed`
  is an audited speed bump, **not cryptographically verified consent**.
- In particular, an authorized client can fabricate discovery or invocation
  references. An authenticated, client-origin event provider and provenance
  resolver are required before claiming hard proof of invocation.
- This branch touches neither PR #42 nor historical sealed playbooks.

## Suggested verification

Run `python -m pytest -q tests/test_playbook_activation.py` and
`python -m pytest -q tests outer_loop/tests` on an isolated clone.
Confirm: unapproved/incorrect/changed task blocks before worktree
creation; command mismatch fails; disabled mode leaves legacy tests alone;
the MCP exposes all four tools; and a real Claude Desktop Skill invocation
is represented by *observed* evidence rather than a fabricated ref.

After PR #42 is merged, reconcile the strict builder workflow receipt with
this activation record, avoiding duplicate or contradictory gates.
