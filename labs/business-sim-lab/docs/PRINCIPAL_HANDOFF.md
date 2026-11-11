# Claude Desktop Principal handoff

The standalone laboratory is at `/home/aipc/business-sim-lab`. It is intentionally disconnected from AQ-007, production FIES, factory services and Claude MCP configuration.

Actually tested:

- Vending Bench scripted provider-free 30-day reference baseline, seed 1, repeated identically.
- Mesa 3.3.0 official-style wealth example and minimal two-provider market, seed 17, repeated identically.
- SimPy 4.1.1 two-policy factory-capacity simulation, seed 23, repeated identically.
- Magentic Marketplace 0.1.0 provider-free lexical discovery plus 95 upstream protocol/platform tests; no live LLM, PostgreSQL, payments or UI.

Use:

```bash
/home/aipc/business-sim-lab/scripts/resource-check.sh
/home/aipc/business-sim-lab/scripts/smoke-all.sh
cat /home/aipc/business-sim-lab/results/consolidated-results.json
sha256sum -c /home/aipc/business-sim-lab/evidence/SHA256SUMS
```

Operational rules:

- Keep each run under the provided 200% CPU, 3 GiB RAM, zero-swap limits.
- Run one simulator at a time; do not use GPU, display `:98`, paid providers or local inference.
- Never point simulator storage at production databases or AQ-007 paths.
- Simulation results may enter experimental FIES only after Claude explicitly reviews the schema, provenance, seed, limitations and hashes; this lab does not write FIES itself.
- Factory-facing tools should remain a thin deterministic CLI adapter: list, bounded run, result query, evidence export and stop. Do not add another orchestrator.
- Owner approval is still required for production integration, persistent services, new network listeners, credentials, ERPNext, or any merge.

AQ-007 remains entirely Claude-owned. Do not copy results into it, rescore it or use its branch/worktree.
