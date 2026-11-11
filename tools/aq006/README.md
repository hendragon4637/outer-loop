# AQ-006 harness (dev tooling, not deployed)
Generalizable self-improvement experiment, Mode B (non-isolated, disposable). INTERNAL evidence.
- `gen_dev.py` -> `tasks_dev.json` (public dev split D1-D4).
- Selection (S1-S4) and acceptance (X1-X4) specs are sealed on the AI device only; sha256 in `claude/AQ-006_preregistration.md`; published after the experiment.
- `behavior.js` offline Playwright behaviour-check runner; `score6.py` = (checks passed + 10 gates) / (checks + 10), reuses `tools/aq005/score.py` gates and `tools/artifact_probe` + `tools/aq005/probe_extra.js`.
- `stats.py` pre-registered paired statistics, task-clustered bootstrap, verdict.
