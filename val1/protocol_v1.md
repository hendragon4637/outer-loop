# AQ-002 evaluator validation protocol v1 (frozen BEFORE any evaluator run)

Artifacts: manifest.json (sha256 in SHA256SUMS). Held-out singles S1-S5 are existing third-party/other-session HTML never used in rubric design;
P1pre/P1post are the real parent/child renders of factory commit f4002ad (fix: wrap tables, stop horizontal overflow); DB/DC are the
dashboard baseline (fresh blockers, 482f6c24...) and candidate-2 (5f8d962f...), same FIES snapshot.

Ground truth is produced by deterministic tools, not by the Principal or any evaluator: headless Chrome probe + axe-core 4.10.2 (wcag2a, wcag2aa).
Visible-defect classes and thresholds (frozen):
- overflow_h : page scrollWidth > viewport at 390px wide.
- low_contrast : axe color-contrast nodes >= 3 (at 1280 or 390).
- tiny_text : >= 10 text nodes with computed font-size < 11px.
- clipped_text : >= 1 element with overflow-x hidden whose content is wider than its box.
Tap-target size is NOT a class (too noisy). Defects not observable in a screenshot (missing labels, lang, landmarks) are out of scope here.
Task questions (truth from DOM): Q1 first h1 text; Q2 number of h2 headings; Q3 label of first button.
Evaluator sees only neutral-id screenshots (1280-wide tiles <=5 x 1800px, 390-wide tiles <=2 x 1600px). It never sees the probe, axe output or source.
Evaluator output per artifact: for each of the 4 classes: present yes/no/cannot_tell + evidence; free-form extra defects; answers Q1-Q3; no preference labels.
Metrics: per class TP/FP/FN/TN and precision/recall (cannot_tell counted as miss for positives, as not-claimed for negatives); Q accuracy (Q2 exact);
Cohen's kappa between the two independent runs per singleton; pair preference: P1 truth = post better than pre (fix); D truth = none (diagnostic).
No threshold or class is changed after seeing evaluator output. n is small; no significance is claimed.
