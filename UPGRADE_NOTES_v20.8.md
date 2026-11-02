# v20.8 Experimental Campaign Upgrade (additive to v20.7)

## Status and scope

**Implemented and tested locally:** persistent campaign ledger (SQLite), content-addressed immutable JSON artifacts, all 12 domain synthetic templates, baseline/candidate execution via deterministic fixture or explicit JSON-command adapter, structural grading, FIES event linkage, campaign pause/resume, manual interruption reconciliation, iteration history, and candidate-only proposals. The existing v20.7 source remains included.

**Not implemented / not demonstrated:** genuine autonomous Claude Desktop invocation, production-grade independent domain-specific evaluators, LLM-based adaptive scenario synthesis, learning-based optimization policy, protected held-out isolation service, 24/7 daemon, distributed concurrent workers, secure sandbox provisioning, automatic PR authoring or automatic production adoption. No benchmark shows a measurable Principal improvement yet. These are still integration milestones, *not* features to infer from an automated fixture smoke-test.

**Important:** This package is an experimental v20.8 foundation, **not** the entire multi-release v20.8–v21.1 upgrade. It must not be treated as a complete self-improving factory.

## Running the standalone experiment CLI

Requires Python 3.10+ (developed/tested with Python 3.13). No extra packages are required for this isolated CLI. The rest of the v20.7 application has its own requirements, including optional LangGraph integrations.

From this directory:

```bash
python campaign_cli.py --base /srv/factory-state create --domain software_engineering --profile examples/principal-profile.json --limit 10
python campaign_cli.py --base /srv/factory-state run camp-REPLACE --steps 10
python campaign_cli.py --base /srv/factory-state history camp-REPLACE
python campaign_cli.py --base /srv/factory-state inspect camp-REPLACE
python campaign_cli.py --base /srv/factory-state pause camp-REPLACE
python campaign_cli.py --base /srv/factory-state resume camp-REPLACE
```

If a run fails or its host shuts down mid-run, it remains visible and will *not* be silently repeated. Inspect and reconcile deliberately:

```bash
python campaign_cli.py --base /srv/factory-state reconcile camp-REPLACE --reason 'reviewed failed attempt and restarting next case'
```

An OS-level scheduler such as systemd timers can re-invoke `run --steps 1`; schedule and persistence configuration are not installed automatically. Run only **one active campaign worker** per campaign in this prototype.

## External execution adapter contract

The optional `command` executor is configured using an admin-owned JSON config, e.g.

```json
{"type":"command","argv":["/opt/factory-worker/bin/evaluate-principal"],"timeout_seconds":120}
```

It passes a JSON request to stdin with `scenario`, `profile`, `phase`, `campaign_id`, and `iteration`. Response must be a single JSON object on stdout, including `answer` (string), `evidence` (array), `limitations` (array), and `scenario_id` (same as request). It uses no shell. **This is a protocol definition, not a bundled working Claude Desktop bridge.** A trusted operator must supply an existing authorized executor and secure its OS identity, network policy, resources, inputs and credentials. Do not point it at arbitrary untrusted commands or grant it production write access.

## Research validity

The bundled fixture always returns structurally valid responses; it performs no model inference. The grading checks schema completeness and provenance only. It explicitly sets `independent_domain_quality: not_evaluated` and `eligible_for_adoption: false`. A campaign's 100% structural pass rate must never be reported as improved problem-solving quality. More rigorous evaluator integrations and separately protected holdouts are required.

## Version history

Each run contains immutable SHA-256 references to its scenario, Principal profile, outputs and assessment. Artifact bytes are stored under `intelligence/campaigns/blobs/`; history is indexed by `intelligence/campaigns/campaigns.sqlite3`. FIES events live in the existing `intelligence/fies.sqlite3` store. Back up both directories consistently for durable recovery. The active production Principal is never modified.

## Security, evidence and limitations

- Configuration metadata for a command adapter may be visible in the campaign database; do **not** place credentials or sensitive payloads there.
- The command executor's stdout is recorded as an artifact; redact secrets upstream and apply retention policies.
- JSON blobs are write-once by hash, but local files are not tamper-proof against a privileged attacker. For stronger integrity, sign manifests and use restricted/immutable object storage.
- Current `holdout` markings are annotations, **not** access isolation. A true independent evaluator must own and enforce hidden dataset access.
- Caution: imported existing third-party assets and the v20.7 code have not been comprehensively retested in this environment.

## Follow-up integration required for full vision

1. Connect a genuine authorized worker and verify outputs/evidence with executable acceptance tests.
2. Implement independent domain expert/evaluator execution and durable held-out boundaries.
3. Add measured adaptive scenario difficulty/distribution and quality-driven proposal search, not just rotating templates.
4. Integrate reviewable GitHub PR proposals and human approval for any production config adoption.
5. Add systemd-managed single-worker scheduling, backup, restore and restart acceptance tests on Ubuntu.
6. Run real Claude Desktop Principal sessions separately and correlate their traces with Ubuntu campaigns; do not conflate them with cloud worker runs.
