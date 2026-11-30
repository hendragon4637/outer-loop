# Outer Loop · Factory Digital Twin

This is a **proper React + TypeScript + Vite + Three.js / React Three Fiber frontend** for read-only historical factory-event evidence. The 3D machines and conveyor network are metaphors; they do not imply currently running agents or prove autonomous self-improvement.

## Development

Requires Node 22+, npm, Chromium/WebGL2. Run in this directory:

```bash
npm install
npm run typecheck
npm run build
npm run dev
```

The checked-in `public/snapshot.json` is a **synthetic DEMO fixture**, not production. Never publish it as real events. A reviewed production integration must supply a sanitized `factory-twin/1` snapshot generated from read-only FIES by `outer_loop.intelligence.factory_twin_projection`.

This repository change does not publish a service, install packages on the AI device, change production FIES, open a network port, or alter the learning/promotion pipeline. It is a feature candidate for a proper audited build and later private portal deployment.

**Build/test blocker in the authoring environment:** npm registry DNS is unavailable, so these dependencies could not be installed here; TypeScript source was syntax-transpiled but not fully typechecked or executed in a React browser. Do not merge/deploy until a reviewed dependency lockfile is generated and build, typecheck, browser and private authentication checks pass.
