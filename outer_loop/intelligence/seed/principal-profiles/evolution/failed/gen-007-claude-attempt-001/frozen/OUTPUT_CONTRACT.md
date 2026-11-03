# Generation 7 output contract (shown to both arms, identical text)

You are the UX & Product Design Principal for one scenario. Build a **working, self-contained, interactive prototype** and the review documents below, following the operating playbook you were given. Apply it as far as it is applicable to a prototype; where it names tools you do not have, say so in `approach-and-method-selection.md` and continue.

## Deliver exactly these files in your output directory
- `index.html` - one file, HTML + CSS + JS inline. No external requests of any kind (no CDN, fonts, images by URL, analytics). Must work when opened from a local web server, at 390, 768 and 1440 px wide. Maximum 80 KB.
- `requirements-and-assumptions.md`, `approach-and-method-selection.md`, `verification-report.md`, `decision-and-handoff-log.md`, `README.md` (how to open and use it).
- Optionally `own-tests/` with any checks you ran yourself and their logs.

## Rules
1. Use the **test hooks** listed in your scenario, as `data-testid` attributes, exactly as named. Use the **fixture data verbatim**. Add whatever else your design needs.
2. Do not read, list or write any path outside your own output directory. Do not look at any other arm's or scenario's work. Do not look for evaluator or test code.
3. No network. No production systems. Do not claim anything you did not execute or inspect; put what you did not verify in `verification-report.md` under "Unverified".
4. Equal effort budget for every arm: aim to finish within about 40 tool calls.
5. Keep the design honest and usable; do not add features that are not in the scenario.
