# Factory 3D Digital Twin — research (2026-11-13)

## Existing code and integration

Private GitHub `hendragon4637/outer-loop` master `fb591dfd4705ba8405caac2c899b5a3e06f77811` after PR #87.

- `outer_loop/intelligence/factory_performance.py` already reads FIES with SQLite read-only and `clean_events` verifies payload SHA-256, deduplicates and excludes disposable events.
- `deploy/performance_dashboard/refresh.sh` snapshots FIES, builds a Python dashboard inside bubblewrap without network, leak scans, atomically publishes releases and retains prior versions. This is a 15-minute snapshot, NOT live telemetry.
- `deploy/human_portal/portal.py` serves the existing Performance Dashboard with Basic Auth, loopback-only SSH forwarding and strict CSP. A new React JS route would require separate scope-specific CSP; never weaken `/performance/` globally.
- `outer_loop/intelligence/artifact_evolution_evidence.py` provides an offline verified artifact bundle. Deep-linking it into the digital twin requires separate privacy review.
- `docs/architecture/README.md` documents Principal, Inner Loop, promotion, FIES and learning authority boundaries. Visual animation must never conflate event existence with independent self-improvement.

## Technology decision: proper FE, not bespoke static WebGL

The owner explicitly prefers maintainable full frontend technology even if the repo grows. Select **React 19, TypeScript, Vite 7, Three.js and React Three Fiber 9**; use `@react-three/drei` for controls and reusable geometry. R3F 9 is compatible with React 19; R3F 10 is alpha as of research. Sources:

- React Three Fiber introduction: https://github.com/pmndrs/react-three-fiber/blob/master/docs/getting-started/introduction.mdx
- Vite production build and relative base: https://vite.dev/guide/build.html
- Playwright Chromium testing: https://playwright.dev/docs/browsers
- OpenTelemetry span semantics for future real timing: https://opentelemetry.io/docs/concepts/signals/traces/

Alternatives: raw WebGL rejected (maintenance), Babylon.js capable but less aligned with standard React UI; Next.js adds an unnecessary server. React Flow could support a separate 2D accessible fallback, but not the requested 3D visualization.

## Truth, privacy, security and operational boundaries

1. FIES point events alone do not establish full end-to-end process durations. Replay observed events only; do not fabricate live machines or connected run trajectories.
2. A 15-minute-old snapshot is **historical**, even if freshly generated; young snapshots still are not live.
3. Unknown event types, invalid timestamps, failed SHA-256 checks, missing provenance and absent stages must remain **unavailable**; a stage with no events is not proven idle.
4. Project IDs, raw event payloads, local paths, secrets and agent conversations must not go to the browser.
5. User-selected play/pause only; no automatic animated success when the factory is not running.
6. No new public port, FIES mutation, self-improvement promotion, runtime scheduler or root credentials.
7. The real frontend must ship with dependency lockfile, a build process, WebGL fallback and browser tests before owner merge/deployment.
8. The existing performance dashboard must retain its standalone read-only CSP and route.

## Environmental limitation in this source-authoring session

NPM registry DNS access is unavailable. We authored a React frontend and syntax-checked TypeScript transpilation and Python projection logic, but could not install frontend dependencies, generate a reviewed npm lockfile, run `npm ci`, execute a React build or screenshot this specific React application in Chromium.

Treat the PR as an implementation candidate requiring build/test completion; do **not** claim browser-verified production readiness from this session.
