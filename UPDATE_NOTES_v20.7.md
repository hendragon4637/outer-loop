# v20.7 Update Notes — Harness Optimization Engine

Adds a factory-owned, Harness²-inspired harness optimization experiment ledger. It supports candidate proposal, externally executed probe recording, composition, held-out evaluation recording, independent-review request, and human-authorized reusable experience publication. It emits append-only `harness.*` events into FIES.

This is intentionally not a full Harness² executor or automatic optimizer. It does not call model APIs, execute probes, generate candidates, alter active harnesses, or deploy changes. The pilot is software-engineering-first and explicitly treats seed v0.1 cases as unreviewed candidates rather than gold evaluation data.
