# Validation Checklist — each profile must pass before production use

- [ ] Schema and profile manifest parsed; shared Principal Core explicitly loaded and cannot be overridden.
- [ ] Domain classification, scope and human approval policy reviewed.
- [ ] Installed dependencies recorded with version, OS, source/commit, license and SBOM.
- [ ] MCP client/server transport compatibility and tool list verified live.
- [ ] Credentials isolated; only authorized systems can access secret storage.
- [ ] Restricted provisioner denies arbitrary shell and unapproved actions.
- [ ] Read/write gates tested against attempts at unauthorized file, network, DB and Git modifications.
- [ ] Task submitted through durable factory bridge; resume/retry and result receipt tested.
- [ ] Inner Loop promotion and Outer Loop independent review distinguish exact artifact hashes.
- [ ] 3 domain tasks, one adversarial task and one unavailable-tool fallback executed.
- [ ] Baseline comparison, costs/latency, evidence, failures and human intervention recorded in FIES.
- [ ] Accessibility, citation integrity, privacy, licensing and domain risk checks performed.
- [ ] Rollback to previous profile and removal/disconnection of MCPs tested.
- [ ] Production gates approved by human; no silent policy/evaluator changes.
