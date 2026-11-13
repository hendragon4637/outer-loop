# Factory Digital Twin v1 — plan and implementation specification

**Status:** React frontend candidate, owner-controlled feature PR. No merge/deploy/public host changes are authorized.

## Intended product

A real React/TypeScript frontend, using Three.js + React Three Fiber and Vite. Modular 3D scene with eight selectable stations: Intake, Principal, Inner Loop, Evaluation, Promotion, FIES, Learning and Delivery. Accessible station controls, historical event ledger, user-triggered event replay/scrubber, camera orbit, limited station illumination, provenance hashes and counts. Dark responsive dashboard UI.

## Source of truth and animation rules

```mermaid
flowchart LR
 F[FIES database] --> S[Existing hash-verified clean_events]
 S --> P[Sanitized factory-twin/1 projection]
 P --> A[Private authenticated same-origin snapshot]
 A --> R[React event inspector]
 A --> T[React Three Fiber replay]
```

The projection uses FIES read-only snapshot and preserves original records. Never export original payloads, source paths, raw project identifiers or event IDs; use 16-hex hashed event references. Allowlist stage prefixes and timestamp formats. Cap at 1,200 events, count losses and unknown types, and mark all playback HISTORICAL / NOT LIVE. The checked-in `public/snapshot.json` is **DEMO FIXTURE** and must never be represented as real production activity.

No new agents, worker, model calls, budget, experimentation or automatic playbook promotion. This is observability ONLY.

## Modules

- `frontend/factory-twin/`: React 19 + TS + Vite app with scene, inspector, legend, timeline and responsive CSS.
- `outer_loop/intelligence/factory_twin_projection.py`: CLI reading SQLite in `mode=ro`; emitting a bounded minimized historical snapshot JSON into a new private output path, or dry-run counts.
- `tests/test_factory_twin_projection.py`: deterministic schema, digest, privacy, classification, cap, invalid input tests.

## Completion plan before merge

1. Dependency resolution: obtain trustworthy npm registry access in a controlled developer environment, pin transitive dependencies by generating and reviewing `package-lock.json`. Run `npm ci` and audits. Avoid CDN and supply-chain shortcuts.
2. Run `npm run typecheck`, `npm run build`, `npm test`, full focused Python tests. Fix real errors and add regression coverage.
3. Add WebGL-unavailable fallback and keyboard accessible 2D depiction. Test mobile, low GPU performance and `prefers-reduced-motion`.
4. Playwright/Chromium actual scene test: WebGL context, machine click/selection, event scrub, stable timestamps, empty & stale states, no outbound connections, console errors and screenshot comparison. Attach evidence and hash it.
5. Integrate to the existing isolated read-only dashboard release publishing: build frontend in its own *reviewed dependency/build stage*, create sanitized JSON from approved snapshot, leak scan and atomically publish a complete immutable directory.
6. Add a **new dedicated authenticated route** on the loopback-only human portal, with correct JS/CSS/JSON MIME types and strict CSP for only local hashed frontend assets. Preserve old /performance/ route and its stronger CSP.
7. Test real, **non-sensitive** device snapshot and replay; distinguish source events from true lifecycle correlation. No deployment without owner merge and Claude Desktop preflight.
8. Owner reviews PR and merge; Claude Desktop remains production deployment authority.

## Acceptance

- Proper React/R3F app builds in locked dependency environment, no external runtime asset requests.
- 3D scene is real WebGL, is selectable and usable, data reflects verified recorded facts.
- Replay only animates actual selected historical events; empty and stale states don't invent progress.
- Any raw/invalid/unmapped events never appear as verified.
- Browser remains usable without WebGL and with reduced motion.
- Performance dashboard unchanged; new view requires existing authentication and no new listener.
- No FIES production mutation or independent self-improvement claim.
- Desktop and mobile screenshot evidence and full test results attached before ready-for-review.

## Current status

Implementation candidate source produced. Python projection syntax and isolated source tests were exercised; full repo tests and React build/browser tests were blocked by npm registry/network availability in the authoring environment. Initial PR should remain **draft** until verification, lockfile and private integration are complete. Do not deploy the synthetic fixture.

## Required tools

No additional ChatGPT plugin or paid service is intrinsically needed. For build completion: Node 22+, npm registry or approved internal package mirror, Chromium/Playwright, TypeScript/Vite/React dependencies. For device demonstration: existing computer-use-linux MCP is sufficient. No local LLM inference or OpenCode/Promptfoo.
