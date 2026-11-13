# Architecture and verification boundaries

This guide complements the [root README](../../README.md) and the [interactive local dashboard](../showcase/index.html).

## Trust map

```mermaid
flowchart TD
  U[Owner] --> D[Claude Desktop / Principal]
  D --> M[MCP server / guarded capabilities]
  D --> B[Isolated Builder session]
  M --> R[Rails / project lifecycle]
  B --> G[GitHub development branch]
  G --> P[Deterministic promotion gate]
  R --> P
  P --> F[FIES milestone and evidence]
  F --> E[Eligibility decision]
  E --> X[Optional bounded experiment, separate approval]
  X --> V[External reviewer evidence]
  V --> U
```

## Meaning of the boundaries

- **GitHub merge vs. factory promotion:** owner merging factory infrastructure PRs and a product project's guarded `promote_from_github` are distinct pathways.
- **Full-run vs. direct GitHub promotion:** both are implemented; use `run_start` and `run_resume` where full evaluation lifecycle is necessary. A direct code gate alone does not produce an independent audit.
- **FIES receipt vs. actual learning:** a recorded milestone is evidence of delivery, not proof of a better playbook. `candidate_eligible` is a selection signal, not launch permission.
- **MCP reviewer role vs. FR-001 independence:** HTTP reviewer tokens authorize attachment; same-host token custody does not establish reviewer independence. External signing has separate custody requirements.
- **Observe/disabled/enabled:** mode controls recording and classification. Even enabled does not automatically launch experiments or promote playbooks.

## Source map

| Concern | Code |
|---|---|
| Lifecycle | `outer_loop/graph.py`, `outer_loop/nodes.py` |
| Source control | `outer_loop/git_ops.py`, `outer_loop/github_mirror.py` |
| Gated promotion | `outer_loop/promoter.py`, `outer_loop/rails.py` |
| Learning | `outer_loop/learning_evidence.py`, `outer_loop/intelligence/store.py` |
| Research comparison | `outer_loop/quality_graph.py`, `outer_loop/intelligence/principal_evolution.py` |
| Authenticated tools | `outer_loop/mcp_server.py`, `outer_loop/mcp_roles.py` |

## Verified vs. reported

All source paths were confirmed in GitHub at master `351b375` on 2026-11-13. The 715-test result, actual deployed SHA, mode `observe`, budget 0, and no receipts are from the operator's reported deployment session; this documentation did not connect to the device to repeat those checks.
