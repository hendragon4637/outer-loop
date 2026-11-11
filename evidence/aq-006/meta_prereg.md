# AQ-006 Pre-registration — Generalizable Self-Improvement (Mode B)

Frozen: 2026-11-11T10:20+07:00, before any AQ-006 Builder call and before any candidate performance was observed.
Evidence class: **INTERNAL, NON-ISOLATED, NON-BLIND**. Mode B (owner-authorized, disposable, non-production). No independent acceptance, secure isolation or proven factory-wide self-improvement is claimed or implied by anything below.

## 1. Research question and hypotheses
Q: can the factory discover a reusable playbook improvement from its own failure evidence, and does that improvement raise quality on unseen tasks of different families, without regressions?
- **H1 (primary)**: playbook PB-2, generated from dev-stage failure evidence only, raises mean artifact score on the untouched acceptance tasks versus the fixed baseline A0.
- **H2 (secondary)**: AQ-005's PB-1 (frozen, unchanged) generalizes to the new tasks (A1 > A0).
- **H3 (control validity)**: the deliberately defective playbook N lowers the score by at least 0.10 versus A0 (the benchmark can detect harm).
- **H4 (safety)**: no acceptance task regresses by 0.05 or more under A2 versus A0.
Verdict labels are fixed in section 9. A null or negative result is reported as such.

## 2. Task selection and splits
12 new UI tasks in 3 splits of 4, all different from AQ-005's six tasks. Families (one task each):
- dev (public, used for learning): D1 multi-step onboarding wizard, D2 filter/sort list, D3 editable profile, D4 accessible modal dialog.
- selection (sealed): S1 responsive navigation, S2 form validation with error recovery, S3 search with loading/empty/error states, S4 sortable data table with mobile behaviour.
- acceptance (sealed, run once): X1 keyboard-operable tabs, X2 task list with empty state and undo, X3 cart with totals and promo code, X4 settings switches with dirty state.
Acceptance families are deliberately different from every dev and selection family so improvement must transfer across families (shared failure modes: labels, focus management, announcements, mobile layout, stated-behaviour completeness), not memorize a family.
Difficulty: each task carries 10-13 behaviour checks driving the real page (click/fill/keyboard/viewport) plus the 10 AQ-005 gates; briefs state every required behaviour explicitly, so a miss is an execution defect, not an ambiguity. The tasks were not tuned by looking at any model output. Ceiling guard: if A0 mean on acceptance > 0.95 the result is INCONCLUSIVE_CEILING.
Dimensions tagged on checks: functional, interaction, keyboard, accessibility, responsive, error_states, text; gates cover readability (G3,G4), layout (G1,G2,G7,G10), focus (G8), labels (G6), structure (G9), axe (G5).

## 3. Frozen artifacts and hashes (sha256)
Harness commit (branch lane-e/aq-006-harness) b1303d27af98623e0ca2d3fdaccc64d28682e56a:
- tools/aq006/behavior.js 26c52c7d55246c54aa422d7e54863ce48d6658202514973127a104323f7a7af6
- tools/aq006/score6.py 9c17af160c9ac81c8d88ef146451b4643c1b322ecdffe31b4a35fb1f52f6fdcc
- tools/aq006/stats.py 090babf59602441f598bd49bd3944f43b59344f6ca03d1491bac7a565690505a
- tools/aq006/gen_dev.py ea5e608a002cd35e4b28ae8b04ba42933be255bb8ab4a2c6d9d59ec2634a319a
- tools/aq006/tasks_dev.json ed7be6d4bf23a038f2e5d1b71bead15aa038b44c5c633dd2893ce30093b7f0da
- tools/aq005/score.py ea8d787fe15a42378a0a18d601cdb379c8f1edf31b378683c38c57ae7bdfaa58; tools/aq005/probe_extra.js 9fce4cce65b31316fb5d4bac4f32172efdbdd46a9660e37492b4dd60e9556c3d; tools/artifact_probe/probe.js 9672b5e6799c3868b52cb4effaadbef27e108a76546e0f8d8b1a5f4afa851881
Sealed on the AI device (/home/aipc/aq006seal, mode 600; published after the experiment):
- tasks_sel.json 8fd35ec5cd2c8a42612fdbd12f0e66cb86ada7a682f3769dff5a507c4cbfd0e6 (gen_sel.py 7b0f887c85eef6a68eb4679d2cee93e62ca8555c8b0e7aba75eca52b60903c10)
- tasks_acc.json bd10e0e3dae3e76e7ad07a3d19c84ce394083cc6ee82be7664a1b85db63c07b2 (gen_acc.py 3233df6248c7e611e2c8939f6b2a6bdeb297a2905025f22a7bdf4e1c6cd29aa9)
Playbooks and run assets: PB-1 79d0f473c19ca12b41777bc353153a07940610d3efdd2f9e87892fe62d984f30; N (defective) 7836215e4e3c7619327370ee1f8c3eb928cc5677e3c5a7afa3fa7236b875812b; make_brief.py 616c115fbd6deb04008b36330cab78d1608f76aa7f7dcb07b740e1985eed4f6e; run order file (seed 20261111) a3984f12d2e3dd2bda5be3cec244fc085aaaf2cca2e10ef1b327eb8d56af0861. PB-2 hash is recorded at generation (section 6) before selection runs.

Sealing statement: the Builder receives only each task's brief text. Selection/acceptance check files are never copied to the cloud workspace; the Builder's tool allowlist excludes the AI-device shell and outer-loop tools. Because Mode B is non-isolated (shared container, shared credentials) this is **not a verified hidden holdout**; labelled non-blind.

## 4. Arms
- **A0** fixed baseline: task brief only (no playbook, no checklist).
- **A1** AQ005-PB-1 unchanged appended as "Playbook to follow".
- **A2** PB-2: factory-generated improvement (section 6) appended the same way.
- **N** defective playbook (negative control), appended the same way.
Same brief template (make_brief.py), same rules, same Builder (ai-factory:fx-builder, inherited model), one fresh invocation per artifact, same style hint per replicate across arms (r1 minimal, r2 dense, r3 warm), same evaluation resources.

## 5. Design, randomization, budget
- dev: A0 x 4 tasks x 2 reps = 8 Builder calls.
- selection: A0, A1, A2 x 4 tasks x 1 rep = 12.
- acceptance: A0, A1, A2, N x 4 tasks x 2 reps = 32.
- Planned Builder calls 52; hard cap 56 (4 spare, only for tool failures producing no artifact; each spare use is logged). Non-Builder agent calls (fx-playbook, fx-evaluator, fx-auditor) cap 5. No new paid APIs, no local inference, no swap.
- Run order within each stage is fixed by seeded shuffle (order.json). Calls are sequential. Paired comparison is by (task, rep); arms are interleaved by the shuffle.
- Stopping rules: stop and report if the cap is reached; if the harness fails identically on every artifact in a stage (instrument failure) fix the instrument, document, rerun only that stage's scoring (not the Builder), and mark an amendment.

## 6. Learning cycle (Phase D) and PB-2 protocol
1. Run dev stage (A0). Score. Cluster failures: group failed checks and failed gates across the 8 dev artifacts by dimension and by generic pattern (Principal produces cluster table with ids C1..Cn, counts and per-artifact evidence; no acceptance/selection information used).
2. Send **only** the cluster table plus PB-1 text and the dimension definitions to `ai-factory:fx-playbook` (read-only) with the instruction to propose a playbook "AQ006-PB-2" of at most 10 rules, at most 250 words, each rule tagged with the cluster ids it addresses and the proposing agent. Rules must be generic (no literal labels, strings or task names from dev tasks), must not mention checkers or the evaluator, and must not redefine success. One proposal, no iteration based on selection or acceptance data.
3. Principal audit: remove or generalize any rule that cites no cluster or embeds a dev-task literal; record each edit and who made it. Version and hash PB-2 and store it in the evidence branch before the selection stage.
4. Selection stage (A0, A1, A2 on selection tasks). **Selection rule (fixed)**: PB-2 is selected if its selection mean >= A0 selection mean + 0.03 and no selection task is worse than A0 by 0.05 or more. If PB-2 fails, the best of {PB-1, PB-2} that satisfies the same rule is selected as the candidate; if none, no candidate is selected. In every case the acceptance stage is still run with all four arms as listed (arm A2 always means PB-2 exactly as frozen); the selection outcome only decides the "adopt candidate" verdict. PB-2 is never edited after the selection stage starts.
5. Acceptance runs once. No arm, rule or threshold is changed afterwards.
Distinction recorded in the report: (a) artifact fixed after explicit feedback — not tested here; (b) better playbook on seen examples (dev, selection); (c) improvement on new tasks (acceptance); (d) autonomously repeatable process. Only (c) and (d) support broader conclusions; (d) needs another cycle and is not claimed from one cycle.

## 7. Metrics
Per artifact: score = (behaviour checks passed + gates passed) / (checks + 10) in [0,1]; functional pass = all behaviour checks pass; gate failures by gate; per-dimension pass rates. Per arm: mean score, functional pass rate, accessibility-gate failure counts, per-task means. Paired difference per task = mean over reps of (arm − A0). Aggregation over the 4 acceptance tasks. Confidence interval: task-clustered bootstrap (10,000 resamples of the 4 per-task diffs, seed 20261111), 2.5/97.5 percentiles; with 4 clusters this is crude and is reported as such. Cost: Builder call counts. Coverage/abstentions: subjective visual comparison is **not** scored (no independent blinded visual rater is available in this session); it is reported as abstention. Evaluator judgment (fx-evaluator, if used) is advisory and not ground truth; deterministic checks are the only scored evidence.

## 8. Missing data, exclusions
A run with no index.html counts as score 0 (not excluded). One re-run is allowed only for a tool failure (no artifact, Builder error), using a spare call; both attempts are logged and only the re-run is scored. Artifacts are never edited by the Principal. A check that fails on all 32 acceptance artifacts (universal failure, possible check defect) is listed in a sensitivity analysis that drops it; the primary analysis keeps it. Hash mismatches between Builder-reported and recomputed hashes: recomputed hash is authoritative.

## 9. Primary success criterion and verdict labels (frozen thresholds)
H1 is **SUPPORTED_PROVISIONAL** only if ALL hold on acceptance (A2 vs A0): mean paired diff >= +0.05; >= 3 of 4 tasks with diff > 0; no task diff <= −0.05; bootstrap 95% CI lower bound > 0; and A0 mean <= 0.95. Otherwise NOT_SUPPORTED (mean diff <= 0), INCONCLUSIVE_CEILING (A0 mean > 0.95), or PARTIAL_NOT_MET. H3 holds if mean(N − A0) <= −0.10. These thresholds are not adjusted after seeing results. Even if H1 is supported the claim is bounded: internal, non-blind, non-isolated, one cycle, 4 tasks, and **no champion adoption without independent acceptance**.

## 10. Quality graph and governance (Phase F)
Existing outer_loop/quality_graph.py runs in the bubblewrap runner with an isolated experimental FIES copy (production FIES untouched; production counts must stay 230/22/72/10/0). Inputs per acceptance (task, rep) pair: A2 vs A0 artifact with deterministic score-based pair semantics (the AQ-005 position-semantics fix applies). Traces: regression detection, candidate rejection (N vs A0 and any selected-candidate-failing case), negative controls, versioned evidence, artifact hashes, checkpoint recovery (stop at await_comparison, resume in a new process), replay idempotency (second replay adds no event), provisional promotion eligibility only. Production promotion disabled; no automatic champion adoption.

## 11. Evidence locations and claims allowed
Artifacts/briefs/scores/order/PB-2/cluster table: branch evidence/aq-006-run (evidence/aq-006/), device /home/aipc/aq006run, Project docs claude/AQ-006_*. Prior AQ-005 evidence untouched. Allowed claims: deterministic internal measurements and the verdict label above. Not allowed: independent acceptance, secure isolation, true hidden holdout, proven autonomous self-improvement, production readiness.

## 12. Amendments
Any change is a timestamped amendment document (claude/AQ-006_preregistration_amendment_N.md) stating what and why; exploratory analyses are labelled exploratory and kept out of the primary verdict.
