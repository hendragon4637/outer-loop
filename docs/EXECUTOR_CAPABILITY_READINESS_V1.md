# Executor capability readiness v1 — additive rollout

## Why

Python/Node and Playwright MCP have already run inside the production Executor,
but a tool being installed on the host does **not** imply it works in the
Executor's private Bubblewrap namespace. A successful binary lookup also does
not imply functional integration. This feature provides a reproducible,
machine-readable **inventory and actual Bubblewrap visibility probe** without
changing permission or browser behavior.

## Nonnegotiable invariants

- Keep existing `OUTER_LOOP_EXECUTOR_DANGEROUSLY_SKIP_PERMISSIONS=1`,
  `OUTER_LOOP_EXECUTOR_SANDBOX=1`, and deployed Playwright/Chromium integration
  untouched. Do not alter the Chromium registry tmpfs fix.
- No automatic host HOME, reviewer credentials, global MCP, Docker/Podman sockets,
  X11 host sockets, GPU devices, /opt/aipc factory home, or service secrets.
- Do not confuse `PRESENT` (binary lookup) with functionally certified.
- No bypass of Owner signing, frozen tests, canonical dispatch, reviewer,
  approval, budgets, promotions or FIES.
- Swap remains zero. Respect service MemoryMax and concurrency.

## Built-in catalog

| Profile | Minimum | Further examples |
|---|---|---|
| core | Python, Node, Git, Bash, Make | npm, uv, pytest |
| web | Node, npm, Playwright MCP | pnpm, axe, Lighthouse |
| desktop | Xvfb, xdpyinfo | xauth, xdotool, wmctrl |
| data | Python, SQLite CLI | psql, redis-cli, mongosh, dbt |
| native | gcc, g++, cmake | Go, Rust, Java, .NET |
| creative | Blender | Godot, Unity, ffmpeg |
| ai_data | Python | Jupyter, GPU diagnostics |
| quality | Python, Git | Ruff, Bandit, Semgrep, Trivy, gitleaks, k6 |
| artifacts | Python | Pandoc, PDF tooling, ffmpeg |
| containers | Docker CLI | Podman, Buildah |

For each, required/optional tools are a **baseline**, not a complete
definition of the project workload. A project needing a particular runtime or
editor must validate it explicitly before dispatch. Some profiles (creative,
containers, AI) are **not suitable for mandatory installation on a small CPU
device** and may remain missing.

## Commands (no Claude model usage)

Run from the production repository with its Python environment:

```bash
python3 -m outer_loop.executor_capabilities --profiles core,web
python3 -m outer_loop.executor_capabilities --profiles core,web,desktop,data,native,creative,ai_data,quality,artifacts,containers --output /tmp/executor-capabilities-host.json
python3 -m outer_loop.executor_capabilities --profiles core,web --sandbox-worktree /ABSOLUTE/PATH/TO/EXISTING/FACTORY-WORKTREE --output /tmp/executor-capabilities-bwrap.json
```

Sandbox probe invokes `executor_sandbox_v1.from_env()`, so the same path
composition, mounted Node prefix, browser cache and strict MCP requirements
are checked as real Executor launches. This runs a safe Python probe, not
Claude, and does not enqueue or change project state. Use a disposable
worktree with ordinary .git metadata and proper credentials. Do not run a
probe from the factory's own source checkout.

`--require-present` exits 2 if any requested minimum executable is
absent. JSON includes `scope`, `presence`, per-binary paths,
`functional_test: NOT_RUN`, and sandbox isolation result. Record every
report with SHA256, Python version, deployed code SHA and host metadata.

## Optional pinned, read-only toolchain bundles

To make selected external toolchains visible without exposing the host:

```
/opt/aipc/executor-toolchains/
    core/bin/
    web/bin/
    desktop/bin/
    data/bin/
    native/bin/
    creative/bin/
    ai_data/bin/
    quality/bin/
    artifacts/bin/
    containers/bin/
```

Only trusted operators install and audit the files. Each *selected* profile
directory is read-only mounted and its `bin` directory prepended to PATH.
Binaries must have all their runtime dependencies inside the mounted profile
or existing system paths. Do not place symlinks to privileged locations.
Install verified/pinned packages, hash them and retain a provenance ledger.

Enable selected bundles in **worker** configuration only after certification:

```bash
OUTER_LOOP_EXECUTOR_TOOLCHAIN_PROFILES=core,web,quality
```

Default unset: **no additional mounts, no PATH changes**. All profile names
are checked against a fixed catalog. Root is **hard-coded** to
`/opt/aipc/executor-toolchains`; unknown/missing/symlinked profiles fail
closed. This flag is an administrator decision, **not** project-specific
authorization: do not enable any profile that would violate signed policy.

## Functional acceptance matrix on the AI device

Perform each using an isolated disposable worktree, then a policy-authorized
factory canary when needed:

1. **Core**: run Python/Node/Bash, git commit, make test; run a Builder subagent
   using current skip-permissions flag. Keep known-good flags unchanged.
2. **Web**: keep existing Playwright MCP/Chromium canary as a regression,
   screenshot at 1280x800 and 390x844, DOM and axe scan where installed;
   verify screenshot publication and real rendering.
3. **Desktop**: create a *new disposable* Xvfb display and Xauthority cookie,
   test input/screenshot/application cleanup; never reuse shared :98 as an
   untrusted project display. Native desktop MCP within Executor is **NOT**
   implemented by this v1 feature; do not claim readiness without a separately
   scoped, reviewed MCP and socket/device integration.
4. **Data**: SQLite transaction/migration, optional PostgreSQL/Redis/MongoDB
   *isolated test instances*, no production databases or credentials.
5. **Native**: compile and run tiny C/C++, Go/Rust/Java test programs only when
   the exact compiler/runtime is installed. Document unmet architectures.
6. **Creative**: Blender headless render, Godot smoke scene; Unity/Unreal require
   separate licensing, installation, GPU, RAM/storage feasibility and GUI tests.
7. **AI/data**: Jupyter/pandas/NumPy import and a tiny CPU test; no local LLM
   installation, swap or unexpected GPU/ML download.
8. **Quality**: lint, dependency/secret scans, deterministic performance sample,
   axe accessibility, and security baseline.
9. **Artifacts**: generate and inspect PDF, DOCX, XLSX, PPTX, image and video
   examples using packages actually present.
10. **Containers**: DO NOT bind `/var/run/docker.sock` into the Executor;
    test an isolated rootless runtime outside the host daemon if available.
11. **Networking**: validate local HTTP/WebSocket/gRPC from isolated fixtures,
    DNS/egress restrictions and loopback exposure; do not claim network
    isolation solely from Bubblewrap filesystem mounts.
12. **Reliability**: simulate an allowed usage-limit/handoff interruption,
    verify canonical reconciliation, no duplicate enqueue/promotion,
    traceable receipts, cleanup, resource caps, and independent reviewer role.

Record **PASS / FAIL / BLOCKED / UNSUPPORTED / NOT_TESTED** with
actual commands, exit codes, checksums, screenshots and logs for each area.
No silent skips. Keep profile deployments opt-in and small by default.

## Known non-goals and outstanding engineering

This PR is **not** an all-tools installer, a desktop GUI MCP bridge,
a Docker-in-sandbox implementation, network namespace enforcement, an
independent reviewer security boundary, or a fix for handoff
`ExceptionGroup` and Claude usage-limit resume. Those are distinct changes
that need real device evidence before production activation. The catalog and
certification report make these gaps explicit instead of failing late during
user projects.

References: Bubblewrap README/CLI docs, Claude Code MCP documentation,
Playwright MCP, Xvfb manpage, Docker Engine socket security docs.
