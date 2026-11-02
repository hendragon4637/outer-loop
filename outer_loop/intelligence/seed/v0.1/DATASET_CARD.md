# Dataset Card — Factory Seed Corpus v0.1

- **Version:** 0.1
- **Created:** 2026-10-30
- **Purpose:** bootstrap FIES evaluation and knowledge graph with non-empty, reviewable seed data.
- **Included:** 51 original evaluation candidate cases; 71 knowledge records; 24 external benchmark source records; neutral graph; OpenMetadata mapping bundle.
- **Language:** primarily English; one Indonesian/English mixed-language robustness case.
- **Domains:** all 12 domains in the factory domain catalogue plus cross-domain orchestration.
- **Intended uses:** schema validation, routing tests, workflow dry-runs, rubric calibration, human curation, metadata/graph integration prototypes.
- **Out-of-scope:** claim of expert validation, production model training, external benchmark leaderboard comparison, legal or clinical ground truth.
- **Source:** original seed scenarios and curated metadata authored for this package; external benchmark registry contains source links only.
- **Labels:** every evaluation case is `candidate_needs_human_review` and `not_gold`.
- **Licensing:** package-authored content may be used internally; third-party datasets remain subject to their upstream terms. Do not redistribute third-party content without checking.
- **Bias/limitations:** small, deliberately balanced bootstrap set; English-centric; authored by one curator; not representative of real factory traffic; expected checks require expert review.
- **Maintenance:** immutable versions; corrections published as v0.2 etc.; retain source and transformation lineage.
