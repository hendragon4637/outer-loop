# RAIB Phase 1 v3 — Quality-first curation and native-preview repair

Status: **STAGING FIX COMPLETE — HUMAN REVIEW REQUIRED**

This changeset is staging-only. It does not deploy, merge, promote a professional
exemplar, extract REA mechanisms, or alter production data.

## Baseline and scope

- GitHub baseline: `0d2b0b0533b507d646bbb2673f678044e2c21d52` (PR #90 merged).
- Production checkout observed: `fb591dfd4705ba8405caac2c899b5a3e06f77811`, clean and unchanged.
- Staging root: `/home/aipc/raib-phase1-v3`.
- Corpus audited: 102 user-facing records plus one evaluator-only isolation
  fixture. All 105 pre-v3 CAS objects matched the pre-change SHA-256 snapshot.
- New records: three complete source bundles. Catalog integrity verified for all
  106 catalog rows (including the evaluator-only fixture), with zero failures.
- Swap remained disabled and unused.

## Root cause and corrective design

The v2 gallery generator produced 34 Pillow metadata cards and registered them as
`gallery-card-v2`. The representation layer checked hashes but did not record
whether visible pixels came from the original artifact. The gallery then attached
those cards as visual evidence. Original source bytes were never lost or changed.

The repair adds additive representation evidence with an explicit kind, original
hash, renderer and version, recipe hash, content origin, validation result, and
`is_authentic_native_content`. A `catalog_card` or `unavailable`
representation can never satisfy the authentic-preview filter. Legacy
representations default to unaudited/non-authentic.

The repair also adds append-only quality decisions and quality-aware search.
`professional_exemplar` is fail-closed: it requires all hard gates, APPROVED
status, and an independent reviewer. This session did not grant that status.

## Genuine corrected previews

Eight source-authentic previews were registered and retrieved:

1. OpenMoji rocket — original SVG rendered in Chromium.
2. The Turing Way — actual Markdown headings and body rendered as a document.
3. W3C PROV Primer — actual HTML title, abstract, and substantive content.
4. Bulma — exact canonical CSS source excerpt, explicitly labeled as code.
5. Iris — actual CSV rows plus a derived scatter plot.
6. House low WAV — waveform decoded from the canonical audio bytes.
7. Poly Haven wood planks — Blender 5.2 render from a complete CC0 1K PBR set.
8. Godot kinematic character — source screenshot plus a successful 300-frame
   Godot 4.7.1 replay (historic mesh warnings retained in evidence).

All remaining legacy metadata cards were reclassified as `catalog_card`.
Records without an authentic preview are explicitly unavailable rather than
silently represented by a title card.

## Quality-first acquisition

Three exact, licensed, inspectable source bundles were ingested as
`strong_functional_reference`, all **PENDING HUMAN REVIEW**:

| Reference | Exact source | Canonical SHA-256 | Native/structural evidence |
|---|---|---|---|
| `ref-v3-polyhaven-wood-planks` | Poly Haven wood_planks 1K, CC0 | `9f16502092bfa269df0b3c529e50fc7e4ccb246d79804fff98bf63b9143744b0` | Blender 5.2 render passed; 2.46 s, peak 744,140 KB |
| `ref-v3-godot-kinematic-character` | Godot demo commit `b761b4cd5718a7118f2c95eb55f181d0a5f004f1` | `54fa85ce31b09f7b6713becf064c2c7069a452a02f5d3f37556d29a9d51c072d` | Import and 300-frame headless run passed |
| `ref-v3-uswds-banner` | USWDS commit `029d6d792241b3b4107a630590a27ee951a152b5` | `1702ba7d044fb6348aeff0c8886bd275fd722b84dbbde85ad1e6ad9ed9f8fe42` | Component source, tests, templates, assets, SCSS and notices inspected; syntax/HTML checks passed |

The official live USWDS page is supporting context only, because it is not
cryptographically tied to that exact source commit. The 8K Poly Haven variant
was rejected for the device resource envelope. The unrelated Godot RPG sample
was not promoted because no native replay was completed.

Current reviewed distribution: 40 conformance fixtures, 45 exploratory
references, 20 strong functional references, and 0 approved professional
exemplars. The evaluator-only fixture is excluded from user-facing counts.

## Retrieval, authorization, and security

- A fresh MCP server process found all eight authentic previews.
- OpenMoji, W3C, Iris, and Poly Haven preview bytes were retrieved and their
  SHA-256 values matched the catalog.
- All three new original bundles materialized read-only for a worker and matched
  their canonical hashes.
- Principal original materialization remained denied.
- TAR traversal, absolute paths, symlinks, hard links, devices, member limits,
  and expansion limits are rejected.
- SVG/HTML validation rejects scripts, event handlers, DTD/entities,
  `foreignObject`, iframe/object/embed/base, external/file/javascript
  references, and external CSS `url()` or `@import`.
- Same-session security review found and fixed the CSS `@import`/style-block
  gap. This is not an independent review.
- Rendering evidence was produced in bounded staging processes; no renderer is
  launched by the reference-bank module itself.

## Verification

- Focused final: **26 passed**.
- Full final: **753 passed, 2 skipped, 24 subtests passed** in 81.26 s.
- Full-suite peak RSS: 165,120 KB; swaps: 0.
- Ruff: passed.
- CAS preservation: 105/105 baseline objects matched; bad 0; missing 0.
- Catalog verification: 106/106 canonical objects matched.
- Repeated quality decisions are idempotent.
- Production checkout and services were not changed.

The initial full-suite attempts failed only because the global interpreter lacked
the MCP dependency and the production virtual environment's editable install
preceded the worktree. The final reproducible command explicitly sets
`PYTHONPATH` to the staging worktree and passes.

## Live Plannotator and FiftyOne

Plannotator thread:
`http://localhost:40861/#thread=msg_01M7KFS49V9SVDEF3T4XGRFYJ8`

The thread contains 3 messages and 33 attached files, including the interactive
HTML gallery, real previews, originals/source bundles, audits, and retrieval
evidence. Six distinct artifact previews were opened in a real browser. After a
non-destructive Inbox restart, the same thread retained all 3 messages and 33
attachments. Publication is evidence delivery, not human quality approval.

FiftyOne 1.22.1 loaded an isolated persistent dataset named
`raib-v3-authentic-previews` containing exactly eight canonical RAIB-linked
preview paths. The GUI showed 8 samples. The temporary listener on port 5151 was
then stopped; FiftyOne is not authoritative storage.

## Acceptance gates

| Gate | Verdict | Evidence/qualification |
|---|---|---|
| PV-01 | PASS | Four bad cards reproduced; root cause documented |
| PV-02 | PASS | 100% preview audit; 105 baseline CAS hashes preserved |
| PV-03 | PASS | Catalog cards fail authentic filtering |
| PV-04 | PASS | OpenMoji original/render mapping and hashes |
| PV-05 | PASS | Actual Turing Way content visible |
| PV-06 | PASS | Actual W3C PROV content visible; active/external HTML refused |
| PV-07 | PASS | Bulma is truthfully labeled source excerpt |
| PV-08 | PASS | Table/chart, audio, 3D, and game modalities |
| PV-09 | PASS | Malicious input, archive, and CSS cases covered |
| PV-10 | PASS | Fresh-process source/preview retrieval and hashes |
| PV-11 | PASS | 33 attachments, six opens, restart persistence |
| PV-12 | PASS | Independent gate prevents fixture promotion |
| PV-13 | PASS | 753 passed, 2 skipped, 24 subtests |
| PV-14 | PASS | Production unchanged; swap 0; resources bounded |
| PV-15 | PASS | 34 cards reclassified; no fabricated quality success |
| PV-16 | PASS | FiftyOne GUI showed 8 genuine samples; listener stopped |
| PV-17 | PASS | Reviewable branch/PR, baseline and evidence hashes |

| Gate | Verdict | Evidence/qualification |
|---|---|---|
| AQ-01 | PASS | Master, PR #90 and production HEAD verified |
| AQ-02 | PASS | 102-item audit; originals preserved |
| AQ-03 | PASS | Exact sources, revisions, rights, accepted/deferred/rejected ledger |
| AQ-04 | BLOCKED | Three strong cross-domain candidates exist, but no independent approval for “excellent exemplar” |
| AQ-05 | BLOCKED | Structural/native gates pass; subjective excellence awaits independent review |
| AQ-06 | PASS | Original and preview interfaces demonstrated |
| AQ-07 | PASS | Quality-aware/best-only search excludes filler |
| AQ-08 | PASS | Live real-artifact gallery; human review explicitly pending |
| AQ-09 | PASS | Thread history and attachments persisted |
| AQ-10 | PASS | Optional FiftyOne audit completed and stopped |
| AQ-11 | PASS | Security, authorization, archive and evaluator isolation tests |
| AQ-12 | PASS | Full regression and zero swap |
| AQ-13 | PASS | IDs/hashes preserved; decisions idempotent |
| AQ-14 | PASS | Draft PR prepared; no merge/deploy |
| AQ-15 | PASS | Reviewer bundle and owner acceptance queue prepared |
| AQ-16 | PARTIAL | Fresh simulated MCP client passed; Mac/Windows Principal client not tested |

## Evidence and reproduction

Evidence root: `/home/aipc/raib-phase1-v3/evidence`

Key files:

- `PREVIEW_DEFECT_ROOT_CAUSE.md`
- `ALL_REFERENCES_PREVIEW_AUDIT.csv`
- `CANONICAL_TO_PREVIEW_MAPPING.json`
- `ACQUISITION_LEDGER.csv`
- `EXISTING_102_AUDIT.csv`
- `FRESH_MCP_RETRIEVAL.json`
- `WORKER_MATERIALIZATION.json`
- `PLANNOTATOR_THREAD_AFTER_RESTART.json`
- `CATALOG_OBJECT_INTEGRITY.json`
- `FULL_PYTEST_FINAL.txt`
- `EVIDENCE_SHA256SUMS.txt`

Reproduce the final suite:

```bash
cd /home/aipc/raib-phase1-v3/worktree
PYTHONPATH=$PWD PYTHONHASHSEED=0 \
  /opt/aipc/meta-outer-loop-system/.venv/bin/pytest -q
/home/aipc/.local/bin/ruff check \
  outer_loop/reference_bank.py outer_loop/reference_previews.py \
  tests/test_reference_bank.py tests/test_reference_previews.py
```

Rollback is branch/worktree removal after evidence review. No production rollback
is required because production was not changed. The staging bank and evidence
must remain until the owner explicitly approves cleanup.

## Required human decisions

1. Independently review the three strong candidates; approve, downgrade, or reject
   each without treating this session's assessment as independent.
2. Review the draft PR's schema/API/security design.
3. Perform actual Claude Desktop Principal retrieval on Mac/Windows if desired.
4. Authorize merge/deployment separately. REA extraction remains Phase 2 and was
   not performed.
