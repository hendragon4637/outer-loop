# Runtime placement and read-only preflight

This is an additive guardrail, not a new orchestrator or G0–G6 stage.

1. Read `seed/principal-profiles/v0.3/dependency-placement.json` from a pinned Git commit.
2. Choose the *necessary* capability IDs for the current task, not every catalog entry.
3. Validate the declaration:

```bash
python3 -m outer_loop.intelligence.dependency_placement
```

4. From the **actual declared host and invoking Claude Desktop client**, conduct a smoke probe using an approved installed connection. For every observed selected capability, record: ID, install/execute/invoke host, exact probe, pass/fail, evidence URI/log and operator identity. Do not fabricate observations or infer installation from the manifest.
5. Ask the validator for a fail-closed consistency check on those observations:

```bash
python3 -m outer_loop.intelligence.dependency_placement \
  --domain software_engineering \
  --selected factory-mcp,github,playwright \
  --observations /path/to/trusted-observations.json
```

6. The validator only checks declaration/attestation consistency; **it cannot independently verify evidence authenticity or block arbitrary external shell calls**. The Principal must only route through independently authorized, permission-scoped execution tools. Never treat this module as a security boundary or as proof that a remote connector works. On missing proof, block affected routes and request permission or an approved fallback.
7. Retain manifest SHA, playbook SHA, tool version, smoke evidence and selected fallback in the existing durable task/FIES record when the currently installed integration supports it. Do not claim that FIES ingests these fields automatically without a live end-to-end test.

**No auto-install or auto-promotion.** No Ubuntu OpenCode. LLM-capable execution occurs in approved Windows/Mac clients. Ubuntu remains infrastructure and deterministic computation. No runtime APIs or existing Inner/Outer Loop logic are changed in this PR.

## Sealed production playbook compatibility — Software Engineering

The historical production v0.3 `domains/01-software-engineering.md` is intentionally byte-identical to Git base `42532dba4447c47500086f359e15ac1740e2f603`. Its exact bytes are pinned by sealed Generation 1–6 evidence. **Do not modify or re-baseline sealed records solely to update runtime placement.**

For all **new** executions, the later shared runtime policy in `PRINCIPAL_CORE_OPERATIONS.md`, `CLAUDE_DESKTOP_DEPLOYMENT.md`, this document, and the version-pinned `dependency-placement.json` **takes precedence over conflicting legacy runtime wording in the pinned Software Engineering playbook**. In particular, a legacy instruction mentioning Ubuntu OpenCode or Ubuntu LLM workers is **not permission** to execute an LLM on the AI device. Claude Desktop is the only Principal; use a verified human-device model-driven executor, or block the action. Ubuntu remains eligible for deterministic builds, tests, browser automation, Git, FIES and services.

The pinned Software Engineering methodology sequence (BMAD, Spec Kit, design, implementation, audits) remains valid; only the incompatible host/runtime assumption is overridden. The same boundary applies to any future sealed domain playbook if a historical byte-for-byte dependency is discovered.

For future development, create a clearly versioned successor playbook rather than rewriting a sealed historical baseline. A deployment readiness audit must show the **effective combined policy** and actual live dependency smoke observations, not simply that the old Markdown file loaded. This override is a documentation-level governance rule, **not an automatic runtime enforcement hook**.
