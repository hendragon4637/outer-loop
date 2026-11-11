# Standalone Business Simulation Laboratory

A reproducible, deterministic, no-LLM simulation lab for Vending Bench, Mesa, SimPy and the provider-free protocol layer of Magentic Marketplace.

```bash
./scripts/resource-check.sh
./scripts/smoke-all.sh
jq . results/consolidated-results.json
./scripts/export-evidence.sh
```

Limits: 2 CPU cores, 3 GiB RAM, zero swap, no GPU, sequential tests, no background loops, no shared GUI, no production credentials, no factory or AQ-007 writes.

See `reports/business_simulation_lab_report.md` and `docs/PRINCIPAL_HANDOFF.md`.
