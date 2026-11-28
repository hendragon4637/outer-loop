# RAIB optional EmbeddingGemma 2 sidecar v1

This is an additive, disabled-by-default capability. The canonical RAIB catalog,
CAS, rights decisions, MCP contracts, lifecycle and evidence publication remain
authoritative. The worker reads approved, principal-visible references only;
legacy images require validated authentic evidence and package derivatives require
their own APPROVED state. No pending assets are promoted or embedded by this path.
No new vector database or model package in the core environment.

The sidecar periodically reconciles the catalog as a durable work source, computes
missing content-addressed vectors in bounded batches, prunes unreferenced keys,
validates vector hashes, and rechecks current eligibility at search time. A single
worker serializes inference. Model-free cache reads are supported; the model is
opened only for missing vectors or a query. The state and model runtime cache must
be separate from canonical assets. Images are size-, hash- and format-checked.

## Configuration (default off)

* OUTER_LOOP_RAIB_EMBEDDING_MODE=off|shadow|hybrid (off is default).
* OUTER_LOOP_RAIB_EMBEDDING_SOCKET=/absolute/private/directory/worker.sock.
* Run the worker with the verified isolated LiteRT-LM 0.18.0 environment:
  python -m outer_loop.raib_embedding_vnext --bank-root ACTUAL_BANK_ROOT --state PRIVATE_STATE --model VERIFIED_WRITABLE_SCRATCH_MODEL --socket PRIVATE_SOCKET
* The worker uses CPU and requires a verified model SHA-256, revision and 768
  normalized dimensions. Pillow is required for image indexing.
* Text threshold 0.75 is an uncalibrated provisional baseline; independent
  real-corpus calibration is recommended for quality certification. An explicitly
  owner-authorized provisional deployment may proceed after operational, rights,
  security and gap-control smoke gates, with no claim of certified relevance.
  Visual matching is disabled unless --visual-threshold is explicitly set.
* OUTER_LOOP_RAIB_HYBRID_GAP_POLICY=legacy|conservative (legacy default).
  Conservative is recommended for provisional activation: with a successful
  sidecar response, keep lexical-only candidates supported by the actual seed
  phrase or at least 75% of literal terms (minimum two for multi-term seeds).
  Dense corroboration and dense-only candidates are retained. Aliases and display
  labels alone are not corroboration. This heuristic may sacrifice recall.
  Shadow and off are unchanged; failed sidecar or incomplete text cache falls
  back to original lexical results. Provisional status is reported in interpretation.
* Image keys use a separate preprocessing version; text keys are unchanged.
  Verified PNG/JPEG/WebP previews are normalized to bounded RGB PNG (EXIF,
  white alpha composite, max 1024 pixels per side) in worker scratch only.
  Reindex image keys after upgrade; originals and lineage remain unchanged.
* Install the worker under a separate user/systemd service with 2 CPU equivalents,
  MemoryHigh=2.5G, MemoryMax=3G, MemorySwapMax=0, and independent host guard.
  No production service changes except narrowly scoped MCP configuration at an idle
  deployment boundary. The worker is not automatically installed or started.
* Use shadow first. Off/shadow preserve lexical results, including PENDING
  discussion candidates. Hybrid adds currently approved candidates using
  deterministic RRF. On worker failure, invalid cache, missing socket or timeout,
  the original lexical search is retained.

No real-corpus or concurrent production performance claims are made by the source
implementation. Stage 1 verified CPU multimodal inference and synthetic held-out
quality; approved real cohort was empty. Reconcile approval state read-only and
obtain independent real judgments for quality certification. Owner-authorized
provisional hybrid may instead be activated after the operational gates above.
Never equate owner reference approval with query relevance. Do not auto-approve.
Use the existing verified model and writable isolated cache; don't change drivers,
swap, global dependencies, or invoke Claude. Stop only the new worker on pressure.
Rollback: set mode off, stop only the sidecar, restore previous deployment ref via
the existing deployment process, retain canonical assets and sidecar evidence.
