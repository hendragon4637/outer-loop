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

## Sealed production playbook compatibility — Software Engineering and UX

The historical production v0.3 `domains/01-software-engineering.md` is intentionally byte-identical to Git base `42532dba4447c47500086f359e15ac1740e2f603`. Its exact bytes are pinned by sealed Generation 1–6 evidence. **Do not modify or re-baseline sealed records solely to update runtime placement.**

For all **new** executions, the later shared runtime policy in `PRINCIPAL_CORE_OPERATIONS.md`, `CLAUDE_DESKTOP_DEPLOYMENT.md`, this document, and the version-pinned `dependency-placement.json` **takes precedence over conflicting legacy runtime wording in the pinned Software Engineering playbook**. In particular, a legacy instruction mentioning Ubuntu OpenCode or Ubuntu LLM workers is **not permission** to execute an LLM on the AI device. Claude Desktop is the only Principal; use a verified human-device model-driven executor, or block the action. Ubuntu remains eligible for deterministic builds, tests, browser automation, Git, FIES and services.

The pinned Software Engineering methodology sequence (specify, plan, design, implementation, audits) remains valid; only the incompatible host/runtime assumption is overridden. The sealed text names Spec Kit as its default specification tool. Under the owner decision of 2026-11-04 Spec Kit is not in the active catalog, so for new executions treat that mention as overridden by the Software Engineering workflow selection below. The same boundary applies to any future sealed domain playbook if a historical byte-for-byte dependency is discovered.

**UX (`domains/02-ux-product-design.md`) is sealed the same way.** It is byte-identical to Git base `42532dba4447c47500086f359e15ac1740e2f603` because the sealed Generation 7 baseline and the Playbook Studio comparison pin its exact bytes. The same precedence rule applies: shared runtime policy and `dependency-placement.json` override any conflicting runtime wording in it. Ten domain playbooks (03–12) carry the in-file runtime-placement note; 01 and 02 do not.

For future development, create a clearly versioned successor playbook rather than rewriting a sealed historical baseline. A deployment readiness audit must show the **effective combined policy** and actual live dependency smoke observations, not simply that the old Markdown file loaded. This override is a documentation-level governance rule, **not an automatic runtime enforcement hook**.

## Software Engineering workflow selection (owner decision 2026-11-04)

- **No Spec Kit.** `spec-kit` is removed from `dependency-placement.json` and from the Software Engineering mapping.
- **Primary workflow, pick one:** `matt-pocock-skills` for smaller spec-driven projects, or `bmad` for complex or multidisciplinary projects. Do not run both as roadmaps.
- **`ecc`** supplies optional engineering practices only. It is not an orchestrator and is never required.
- **`figma`** stays optional. Without verified Figma access use its `approved-html-prototype` fallback.
- **Verification:** a capability counts only after a real smoke observation from its actual supported client and execution host. Nothing is installed to satisfy the catalog; a missing capability blocks that path or uses the declared fallback.
- The Inner Loop, Outer Loop, FIES and G0-G6 lifecycle are unchanged.
