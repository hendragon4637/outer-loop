# Experiment design and progressive expansion

## Corpus
- 120 domain cases: 10 distinctly scoped tasks per each of 12 domains.
- 36 cross-domain cases: 12 different three-domain combinations × 3 disruption types.
- 24 factory-improvement cases: 2 improvement targets per domain.

## Generation and research truth
These are authored synthetic workload **specifications**, not solved benchmark questions, certified ground truth, or completed factory experiments. Descriptions use reusable incident templates but domain objectives and verification checks differ.

## Recommended progression
Stage 1 runs software engineering first. Stage 2 adds UX, Data Science and Scientific Research. Stage 3 adds remaining eight domains. Stage 4 runs cross-domain triples. Stage 5 tests self-improvement governance, candidate comparison, and repeated generations. All scenario files are provided upfront, but stages activate through review of fixed gates in `config/stages.json`.

## Baselines and comparisons
Freeze a domain Principal profile and its dependencies per trial. Run baseline and proposed variants on the same task families, use distinct random seeds and isolation when possible, and preserve objective outcomes. Stratify by scenario pattern, difficulty and domain. Create new **development** variants from failures; keep protected holdouts evaluator-only. If changes are not statistically resolved, report inconclusive rather than improved.

## Evidence
Include model/worker version, tool versions, methodology and skill activation, context size where available, human intervention, elapsed time, cost when measured, artifacts and hashes, tests, rubric judgments, failures, governance violations and review outcomes. Use scenario content only for task simulation; evaluator measures the actual result.

## Controlled 'alive' operation
The pack is data + a manual companion runner. Ubuntu can host durable scheduling once a real authorized callable agent is integrated. Resume only from committed checkpoints; if a step had external side effects, reconcile before retry. No background execution or device deployment is performed by this pack.

## Proving improvement
A successful infrastructure loop is not an intelligence improvement. Require paired real-worker runs, independently evaluated actual deliverables, protected frozen holdout test results, regression auditing, and human-approved operational adoption. All twelve domains may have different forms of objective vs expert evaluation.
