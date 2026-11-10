# FR-001 — Independently authenticated frozen-artifact review

Status: DRAFT PR for owner review. Not merged, not deployed. Production promotion workflow is unchanged.

## 1. What this adds
- `outer_loop/frozen_review.py` and tools `frozen_review_register|packet|submit|authorize|status`.
- Review of an EXISTING commit: its Git tree manifest and the acceptance criteria are hashed read-only (no checkout, no rebuild, candidate worktree never modified).
- Identity comes only from an OpenSSH signature (`ssh-keygen -Y`) made on the reviewer's / owner's own machine. The device stores public keys only.
- State is derived from re-verified, append-only FIES events: `candidate_local` -> `independently_reviewed_{pass|fail}` -> `owner_authorized|owner_rejected`. Protected promotion is NOT performed here; `assert_promotable()` is a predicate for a later, separately approved integration and is deliberately not wired in.
- `scripts/frozen_review_offline.py` (stdlib only) builds statements to sign and verifies an exported evidence bundle against the OWNER's own public keys, independent of the device.

## 2. Isolation boundary assessment (observed 2026-11-09, read-only)
| Observation | Consequence |
|---|---|
| Principal shell runs as `aipc` (uid 1001); the factory worker (`outer_loop.job_worker`), Gotify and all factory data run as the same uid | `0600` files protect nothing from the Principal |
| `aipc` has `(ALL) NOPASSWD: ALL` sudo, usable from the shell (`sudo -n`) | Root-equivalent: any host file, process memory or service secret is readable |
| Principal shell environment carries `OUTER_LOOP_MCP_TOKEN`, `OUTER_LOOP_GITHUB_TOKEN`, `OUTER_LOOP_GITEA_TOKEN` (names observed; values never read) | Existing bearer credentials are not isolated from the Principal. The legacy single static reviewer token (`OUTER_LOOP_MCP_REVIEWER_TOKEN` -> client `factory-independent-reviewer`) cannot provide independence on this host |
| `outer-loop-home` is `drwxrwxr-x aipc:aipc`; Bubblewrap/systemd limits apply to the Inner Loop, not to the Principal shell | Registry files, the FIES SQLite file and this code are all writable by the Principal |
Conclusion: on this host no secret can be hidden from the Principal, and no on-host check is a hard barrier against a compromised Principal. A bearer-token registry with `0600` files (the v0.1 spec) would therefore NOT meet the requirement that the reviewer credential is never accessible to the Principal. This PR deviates from that design: no reviewer or owner secret ever exists on the device.

## 3. Requirement traceability
| Owner requirement | How it is met | Evidence |
|---|---|---|
| Reviewer credential never accessible to Principal | Private key stays on the owner's machine; device verifies signatures with public keys | no-secret-storage test; design |
| High-entropy credentials | Owner-generated Ed25519 (or hardware-backed `ed25519-sk`) keys | owner action |
| Distinct builder / reviewer / owner roles | Separate registry files, SSH namespaces, key fingerprints and principal names; overlap rejected; builder has no key and uses `require_role("factory-builder")` | KEY_ROLE_OVERLAP, PRINCIPAL_ROLE_OVERLAP, cross-role tests |
| Identity only from trusted credential | Principal found via `find-principals`+`verify`; payload principal/session never trusted | PRINCIPAL_MISMATCH, spoof tests |
| Expiration, revocation, rotation | `valid-before`/`valid-after`, `revoked_fingerprints` (optionally timestamped), multiple key lines; history stays verifiable via `verify-time` | expiry, revoked, rotation, history tests |
| No credentials in Git/FIES/prompts/logs/MCP responses | No secrets handled. Only public statements, signatures, fingerprints; projections redact to ids/hashes | secret-scan and projection tests |
| Fail-closed | Missing/empty/malformed registry, missing revocation list, bad signature, unknown signer, drift all reject | registry tests |
| Atomic duplicate protection | SQLite `BEGIN IMMEDIATE` + UNIQUE per request and statement, claim tokens, crash resume; local index is append-only via triggers | 8-thread race, crash tests |
| Canonical hash binding | Tree-manifest SHA-256, criteria SHA-256, request id, canonical-JSON statements; live re-hash at submit | stale/mismatch/drift tests |
| Owner authorization separate | Own namespace, own key, own registry file; must reference the exact review; key may not equal the reviewer's | owner tests |
| Self-review rejected | NFKC/casefold/whitespace-insensitive comparison to builder, registrar, contributors, builder key fingerprints, builder session | variant tests |

## 4. Residual risks (not eliminated)
1. **Root-equivalent Principal can edit the device trust registry, revocation list, FIES database and this code.** It cannot forge your signature, but it could substitute a key it controls. Mitigation is detection, not prevention: you must verify with `scripts/frozen_review_offline.py verify` using YOUR OWN public keys and compare fingerprints/`trust_registry_sha256`. Until you do, device-side `independently_reviewed` is only as trustworthy as the host.
2. **Not enforced at promotion.** The protected promotion path is unchanged; nothing yet blocks promotion without a matching review. Wiring `assert_promotable` is a separate, owner-approved change.
3. The Principal prepares the review packet. A misleading packet is possible; the reviewer must independently check `git ls-tree -r -z --full-tree <commit> | sha256sum` in their own clone.
4. A signature proves a key holder signed a statement, not that the review was careful.
5. Reviewer and owner are currently the same human. Separation is by key, namespace and principal name; use different keys, ideally a hardware key with touch for the owner role.
6. Verified only with OpenSSH 9.6 on this host and disposable keys. Hardware-backed keys were not exercised.
7. A review (pass or fail) is terminal per request; a fixed candidate must be a new commit and new request. No reopen path.
8. Time checks (7-day statement window, 5-minute skew, key validity) trust the host clock.
9. Projection allowlist gains three event types (ids/hashes/verdict only); effective only after deployment.
10. Legacy bearer tokens and the deferred GitHub PAT exposure are untouched; this PR does not change or remediate them.

## 5. Owner provisioning and acceptance (performed by the owner personally)
1. On YOUR machine: `ssh-keygen -t ed25519 -f ~/.ssh/aipc_reviewer -C aipc-reviewer` and a different key `~/.ssh/aipc_owner` (prefer `-t ed25519-sk` for this one). Never copy private keys to the device or into any chat.
2. After you approve and deploy this change, put ONLY the public keys on the device, one line each:
   `trust/reviewer_signers`: `owner-reviewer namespaces="outer-loop-frozen-review@v1" ssh-ed25519 AAAA...`
   `trust/owner_signers`: `owner-authorizer namespaces="outer-loop-owner-authorization@v1" ssh-ed25519 AAAA...`
   `trust/revoked_fingerprints`: empty file. Compare `ssh-keygen -lf <pub>` on your machine with `frozen_review_status` output.
3. Review the PR yourself. Run the canary: Claude registers a THROWAWAY artifact (not one of the five candidates); you sign a review with `statement` then `ssh-keygen -Y sign -n outer-loop-frozen-review@v1`; Claude relays it; confirm `independently_reviewed_pass`; export the bundle and run `verify` on your machine; confirm a builder-side self-review attempt is rejected.
4. Only then are the five frozen candidates reviewed through this workflow.

## 6. Promotion gate (added in the second commit)
See `docs/FR-001_security_review.md`. Opt-in via `OUTER_LOOP_FROZEN_REVIEW_GATE=enforce`; default off. Enabling it in production is a separate owner decision and is NOT part of this PR's deployment.

## 7. Non-production canary plan (after an authorized deployment)
Use a disposable base directory and a throwaway repository, never the five frozen candidates or Lane U data.
1. Provision disposable reviewer and owner keys on YOUR machine; place only the public keys in that disposable `trust/`.
2. Claude registers a throwaway commit with its frozen `.outer_loop/task_spec.json`; Claude exports the review packet.
3. In your own clone verify `git ls-tree -r -z --full-tree <commit> | sha256sum`; review; build and sign the statement on your machine; Claude relays it.
4. Confirm `independently_reviewed_pass`; sign the owner statement with the other key; relay.
5. Export the bundle; run `frozen_review_offline.py verify` with YOUR public keys; expect `VERIFIED against your keys`.
6. Negative checks (each must reject): builder self-review; reviewer key used for the owner decision; modified statement; replay; stale commit.
7. With `OUTER_LOOP_FROZEN_REVIEW_GATE=enforce` in the disposable environment only, confirm promotion is refused without the chain and allowed with it.
Only after you accept the canary are real candidate reviews attempted.
