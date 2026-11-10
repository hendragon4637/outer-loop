# Quality graph shadow demo (AQ-004, INTERNAL evidence)

End-to-end run of `outer_loop/quality_graph.py` in an isolated FIES store and checkpoint DB (never production).
Three runs: R1 baseline->candidate pass_provisional; R2 negative control (candidate regresses) reject; R3 revision loop
(iteration 1 tie -> revise -> iteration 2 pass_provisional). Phases A..E run in separate processes (checkpoint recovery;
phase D replays R1 with a fresh checkpoint file and must add no FIES event; phase E prints the trace).

Reproduce (device): `python3 gen_all.py <scratch>/in/pages`; run `tools/artifact_probe/probe.js` on those pages to
`<scratch>/in/probe`; copy `recorded/cmp.json` to `<scratch>/in/cmp.json`; then `bash run_py.sh <worktree> demo_g.py A|B|C|D|E`
(run_py.sh is a bwrap runner: no network, only `<scratch>` writable; edit its paths for your host).
`recorded/cmp.json` holds the blinded pair preferences from internal `fx-evaluator` subagent runs (same trust boundary, not independent).
The candidate pages are authored by the Principal as fixtures: this demonstrates graph mechanics, not Builder capability.
No promotion, no production FIES ingestion, graph.py does not import the quality graph.
