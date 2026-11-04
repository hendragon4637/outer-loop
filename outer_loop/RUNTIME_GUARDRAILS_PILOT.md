# Runtime adherence guardrails — PR #42 isolated verification (v2)

This PR extends the previous **observe-only pilot** with a manual, explicit,
**approved-client Inner Loop + independent reviewer** route in `strict` mode.
It does not run a coding LLM on Ubuntu. No extra orchestrator, no new services,
no changes to historical sealed baseline/evolution records.

## Modes

- `OUTER_LOOP_RUNTIME_GUARDS=observe` (default): legacy behavior retained
  for backward compatibility and sealed test replay.
- `OUTER_LOOP_RUNTIME_GUARDS=strict`: legacy Ubuntu `opencode` and
  `promptfoo` launch attempts are denied before spawn; general AI-device
  shell MCP is unavailable, as is arbitrary `plan_executor` shell script
  evaluation, OpenScience Desktop model chat, extra worker targets and
  generic campaign command executors. Deterministic dedicated factory
  tools remain available.
- Invalid values fail closed. A run begun in strict cannot be resumed in
  observe mode without an explicitly reviewed migration.

**DO NOT set strict in the production environment until tested and approved.**
Some legacy bootstrap/auto APIs intentionally fail in strict. In particular,
`run_drive`/`run_auto_inner_loop` still depend on the retired OpenCode runner;
they are not silently rerouted to a potentially untrusted model.

## Strict run lifecycle using the existing factory MCP

1. Start a **new isolated** project/run with factory MCP `run_start`.
   Strict mode is pinned into the run state; the graph pauses at the
   existing `await_inner_loop` checkpoint.
2. In a genuinely approved external Claude coding client/session, use
   the actual selected primary workflow (software: BMAD **or** Matt Pocock).
   Check tool availability in that client. Produce a verifiable commit and
   run real tests. Record the actual invoked skill/tool and its smoke probe;
   an approval-backed method-only fallback must name its approval record.
3. Call `run_resume(..., submission={...})` using the full submission, e.g.
   the shape below. Shortcut `harness_used/gate` arguments are **not enough**
   in strict mode.

```json
{
  "harness_used": "claude-code",
  "commit_sha": "FULL_40_CHARACTER_GIT_COMMIT_SHA",
  "inner_loop_gate_status": "passed",
  "builder_session_id": "builder-session-unique-id",
  "workflow_receipt": {
    "primary_method": "bmad",
    "selected_capabilities": ["factory-mcp", "bmad"],
    "method_status": "invoked",
    "client_invocation_ref": "approved-client-tool-trace-uri",
    "preflight_evidence_ref": "observed-capability-probe-uri"
  }
}
```

   The commit must equal the actual run worktree HEAD. The factory rejects
   missing/mismatched workflow evidence and forbids Ubuntu OpenCode.
4. The precondition runs deterministic checks on Ubuntu, then the graph
   pauses at **`await_external_review`**, skipping Promptfoo and the
   potentially LLM-driven evaluation-plan router. Use `run_status` to
   recover the paused stage after restarting the Claude client.
5. A **different approved reviewer session** inspects the exact submitted
   commit, tests the frozen criteria, retains independent evidence, and
   calls `run_submit_external_review` with:

```json
{
  "artifact_commit_sha": "SAME_40_CHARACTER_GIT_COMMIT_SHA",
  "reviewer_actor": "different-reviewer-session",
  "reviewer_session_id": "different-reviewer-session",
  "review_evidence_ref": "review-trace-uri",
  "findings": [
    {
      "acceptance_criterion_id": "ACTUAL_CRITERION_ID",
      "pass": true,
      "reason": "measured against fixed acceptance criterion",
      "evidence_ref": "real-test-artifact-uri"
    }
  ]
}
```

   Submit **exactly one finding per frozen acceptance criterion**, using
   the actual IDs from `run_status`. The builder/reviewer session IDs
   must differ; findings must target the submitted commit. Claims are
   rejected *before resuming* the LangGraph checkpoint if malformed.
6. Validated review findings and provenance are recorded under the run's
   Git-backed `.outer_loop` evidence and into **FIES**. A missing/broken
   FIES store fails closed in strict mode. A failed criterion escalates for
   an approved client repair/new run rather than starting an Ubuntu LLM
   spec-delta translator. All-pass findings continue to existing promotion.
7. For the **project-level North Star Outer Loop audit**, use the existing
   `northstar_audit_start`, `northstar_audit_submit_plan`, and
   `northstar_audit_submit_findings` tools with **all** criteria routed
   as `use-cloud-browser` when strict. Legacy Promptfoo is never an
   allowed fallback in strict mode; missing cloud results must not pass.
   This remains a separate audit of the promoted project version.

## What is enforced vs merely attested

**Enforced in these code paths:** exact Git commit at builder handoff,
allowed builder client label, one declared primary workflow, required
method/preflight refs, complete criterion coverage, separate claimed
builder/reviewer session IDs, valid pass booleans, no missing review
evidence refs, strict-mode pipeline routing and FIES-event persistence.

**Not independently proven:** real Claude Skill invocation, identity of the
person behind a provided session ID, cryptographic authenticity of
`review_evidence_ref`, quality of an external human/LLM finding, or
external tool permissions. The current shared MCP access does not provide
a distinct cryptographic reviewer identity. Never claim independent
auditor security on the basis of differing free-form IDs alone.

**Remaining host boundary:** full AI-device SSH access outside the
`shell_mcp` process, externally launched processes, privileged admin
scripts and alternative MCP servers are outside this Python module.
A real security boundary requires separate OS accounts and host tool
permissions, not executable-name filtering. The unrestricted shell MCP
will refuse calls while its own process runs in strict mode, but direct
SSH via a different client remains a separate approval and host-hardening
task.

## Tests for Claude Desktop before considering deployment

1. Checkout the latest PR head in a **disposable clone**, separate from
   `/opt/aipc/meta-outer-loop-system`; do not touch production credentials.
2. Run `python -m pytest -q tests outer_loop/tests` under unset,
   `observe` and `strict`, and capture **actual** results. Then run
   `python -m pytest -q tests/test_runtime_guardrails.py tests/test_shell_mcp.py`.
3. Run scenarios 3–33 in both modes; expect legacy auto-worker scenarios
   to be blocked in strict, but **do not count expected refusals as passes**.
   Diagnose custody scenario 26 separately; never assume its cause.
4. End-to-end: start an isolated strict run, submit a valid approved-client
   builder receipt and actual commit; verify the external-review interrupt,
   rejection of wrong commits, same-session reviewer, missing criterion,
   fake/empty review refs and malicious `pass` type; then submit a real
   independent failing review, inspect escalation and FIES.
5. Repeat on a separate disposable run with passing independent review;
   confirm promotion and actual artifact hashes. Verify FIES events and
   `.outer_loop/external_review_receipt.json`.
6. Run a project-level North Star audit with real external reviewer
   findings; verify missing cloud criteria never revert to Promptfoo.
7. Prove `shell_mcp`, `plan_executor`, campaign wrapper commands,
   `openscience_desktop.send_and_wait`, OpenCode/Promptfoo and
   unreviewed worker targets cannot execute in strict; test runtime
   mode downgrade of a pinned strict run.
8. Review client execution reality, auth boundaries, leaked secrets,
   rollbacks, old-run migration, CI and user-facing status.

Do not merge, restart services, edit sealed evidence or deploy before
the user approves the validated result. Keep `observe` production default.

Graphify/OpenMetadata are deliberately excluded from runtime enforcement:
their installed/seeded but unintegrated status does not address the
execution path. Integrate separately after the real dogfooding test.

## Verification at 802fc7f (disposable, strict) — confirmed remaining weaknesses

- **Builder-authored Makefile runs on Ubuntu.** `make install` (precondition and
  North Star audit environment), `run_make_target`, and the `run/ready/stop`
  live-artifact lifecycle execute commands from the submitted artifact. Proven: a
  Makefile `install` ran a fake `opencode` binary in strict. With
  `OUTER_LOOP_SANDBOX_DISABLED=1` (current AI-device env) nothing confines it.
  Strict is therefore a guard on factory-initiated LLM launches, not on artifact code.
- **No reviewer authentication.** One shared MCP token: the same operator can submit
  the builder receipt and the "independent" review under different labels (proven).
  `review_evidence_ref` / `client_invocation_ref` are never resolved or verified.
- **Legacy-shaped inputs fail in strict by design:** scenarios 5, 8, 10, 14, 21
  (OpenCode/Promptfoo/shortcut submissions), 20, 22 (cloud findings without
  `evidence_ref`/`session_id`), 26 (`OUTER_LOOP_WORKER_EXTRA_TARGETS` fixtures).
