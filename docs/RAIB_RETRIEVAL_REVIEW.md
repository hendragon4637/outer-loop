# Local source-bound RAIB retrieval governance

Run only from the trusted local owner/operator account with catalog write access.
There is intentionally no new MCP mutation, no network approval endpoint, and no
claim that an OS operator cannot forge a receipt: verify the owner's receipt
SHA-256 independently. The CLI uses an explicit human-confirmed flag and named
reviewer, and records the receipt and manifest hashes. It does not certify quality.

    python -m outer_loop.raib_retrieval_review --root BANK --manifest MANIFEST.json --receipt RECEIPT.json --receipt-sha256 VERIFIED_HASH --reviewer "Actual owner name" --human-confirmed

The original Bridge eligibility manifest and receipt are supported without editing.
The receipt must bind the entire manifest (SHA-256 and exact set of record type,
ID, source revision, source/manifest digest and outcome). Only legacy
BLOCKED_GOVERNANCE_IMPLEMENTATION, APPROVE_DERIVATIVE and REVOKE rows are applied;
package decisions use the existing package review mechanism. All selected rows
commit atomically, with current source binding, access, rights, license,
provenance, canonical bytes, previous state and latest event checked. The existing
quality history is not rewritten. A stale batch fails without partial promotion.
Approval results include deterministic event IDs and replay status.

For derivative review, independently inspect the actual source-authentic preview.
Create a new owner-confirmed manifest/receipt using derivative_binding() from the
current catalog plus record_type=derivative, reference_id=derivative_id,
source_or_manifest_sha256=output_sha256, outcome=APPROVE_DERIVATIVE,
previous_status=PENDING, proposed_status=APPROVED and authorization_ref.
The binding includes parent manifest, source member, output, recipe, renderer,
rights, license, source revision and URL hash. The parent must be approved.
Pillow is required for image validation. No existing legacy receipt authorizes
derivatives automatically. New producer kind authentic_source_preview is accepted
only with a current review event; historical approved native kinds are preserved.

For revocation, prepare a new exact receipt with outcome=REVOKE,
previous_status=APPROVED, proposed_status=PENDING, previous_event_id equal to the
current event, and current binding. Reapproval needs a new receipt with the
current previous_event_id. Old approval replay cannot restore revoked eligibility.
Material legacy source-policy edits and new rejection decisions invalidate the
top-level approval through conservative SQLite triggers; the semantic worker
also independently checks the latest event and current binding. The triggers
are installed transactionally on first review. They persist if code is reverted;
rollback should disable embeddings, not delete governance history. Canonical CAS
is read-only to this command. No inference or independent evaluation is performed.

Deploy only with embeddings off, backup the catalog safely, run tests, verify
the old receipt/manifest hash, apply through the command and verify exact eligible
counts. Activate hybrid only after separate production resource and independently
judged real-corpus gates. Do not auto-approve excluded rows or future acquisitions.
