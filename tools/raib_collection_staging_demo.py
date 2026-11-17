"""One explicit staging-only E2E demonstration for the RAIB collector.

This uses a clearly labeled synthetic Principal actor and never claims a real
Claude Desktop approval. It downloads one real pinned public GitHub archive.
"""

from __future__ import annotations

import argparse
import json

from outer_loop.raib_collection import (
    FINAL_STATE,
    Ledger,
    Plannotator,
    drain_jobs,
    load_config,
    poll_decisions,
    publish_batch,
    submit_principal_decision,
    utc_now,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    config = load_config(args.config)
    ledger = Ledger(config["storage"]["ledger_path"])
    rows = ledger.candidates()
    eligible = [
        row
        for row in sorted(
            rows,
            key=lambda item: (
                item.get("signals", {}).get("size_kib", 10**12),
                item["candidate_id"],
            ),
        )
        if row["license_signal"] not in {"", "NOASSERTION", "OTHER"}
        and not row.get("signals", {}).get("archived")
    ]
    if len(eligible) < 3:
        raise RuntimeError("staging demo requires three license-signaled candidates")
    selected = eligible[:3]
    test_config = json.loads(json.dumps(config))
    test_config["policy_version"] = "synthetic-e2e-v1"
    test_config["authorization"] = {
        "principal_actor": "synthetic-test-principal",
        "principal_sessions": ["raib-collector-test"],
    }
    plannotator = Plannotator(
        config["communications"]["plannotator_cli"], "raib-collector-test"
    )
    published = publish_batch(test_config, ledger, selected, plannotator)
    batch_row = ledger.batch(published["batch_id"])
    batch = json.loads(batch_row["payload_json"])
    choices = ("APPROVE", "REJECT", "DEFER")
    decisions = []
    for item, choice in zip(batch["candidates"], choices, strict=True):
        decisions.append(
            {
                "candidate_id": item["candidate_id"],
                "decision": choice,
                "rationale": (
                    "Synthetic staging decision for deterministic E2E validation; "
                    "not a real Principal approval."
                ),
                "license_review": "CLEAR" if choice == "APPROVE" else "NEEDS_REVIEW",
            }
        )
    decision = {
        "schema_version": "raib.decision_batch.v1",
        "batch_id": batch["batch_id"],
        "batch_digest": batch["batch_digest"],
        "review_nonce": batch["review_nonce"],
        "review_message_id": batch_row["review_message_id"],
        "decision_revision": 1,
        "principal_actor": "synthetic-test-principal",
        "decided_at": utc_now(),
        "decisions": decisions,
    }
    submitted = submit_principal_decision(test_config, decision, plannotator)
    accepted = poll_decisions(test_config, ledger, plannotator)
    ingested = drain_jobs(test_config, ledger, plannotator)
    if len(ingested) != 1 or ingested[0]["state"] != FINAL_STATE:
        raise RuntimeError("staging E2E did not produce exactly one terminal ingestion")
    summary = ledger.summary()
    output = {
        "synthetic_only": True,
        "discovered": len(rows),
        "selected_candidate_ids": [row["candidate_id"] for row in selected],
        "published": published,
        "submitted": submitted,
        "accepted": accepted,
        "ingested": ingested,
        "summary": summary,
        "preprocessing_invoked": False,
    }
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
