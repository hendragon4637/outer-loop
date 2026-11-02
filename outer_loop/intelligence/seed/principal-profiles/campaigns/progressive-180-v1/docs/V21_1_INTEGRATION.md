# Integration with factory v21.1

## Compatibility: protocol-level, not direct import
The v21.1 bundled `research_lab_cli.py` creates its own cases via `create_case(domain,index,...)`. It currently has **no `--scenario-file` or external scenario import command**. These 180 scenarios are a richer external workload pack and are **not executed by v21.1's existing CLI merely by copying them into its directory**.

For immediate use, run this pack's standard-library `scripts/campaign.py` to create a run ledger and hand the scenario to an interactive Claude Desktop Principal. Keep its records distinct from v21.1's lab database, or explicitly import them through a reviewed integration later.

## Existing connection points
- Existing v21.1 external command executor contract (`research_lab_cli.py create --executor JSON`) is suitable only for its internally generated scenario inputs; adapter developers must verify behavior, do not silently replace inputs.
- Store individual output artifacts with SHA-256; generate an FIES event referencing run_id, scenario ID, profile hash, artifact hashes and evaluator decision in a **reviewed integration**.
- Reuse the approved GitHub/Gitea versioning and Langfuse tracing when actually connected.

## Suggested change to v21.1, not implemented in this ZIP
Add a validated external-scenario import with explicit schema and SHA-256 verification, frozen partitions and evaluator separation, and authorized worker dispatch. Make this additive; retain legacy `create_case` behavior. This would enable automated consumption of these cases by v21.1 while keeping read-only scenario data separate from evaluator secrets.

## Held-out constraint
The authored `objective_checks` are **public rubric descriptions**, not secret answer keys. A defensible held-out test must reside under separate evaluator permissions. Do not present all 180 shared scenario files as a secure hidden benchmark.
