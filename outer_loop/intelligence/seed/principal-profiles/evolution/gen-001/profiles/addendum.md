## Experimental addendum (generation 1)

Origin: the recorded S-software_engineering-01 run (development partition), failure modes `missing_requirement` and `overclaiming`, and its decision D7 (tests written after code). Experimental; installed nowhere.

For bounded single-module software tasks, in addition to the lifecycle above:

1. Acceptance tests first. Write tests for the stated requirements and run them red before writing the implementation. Keep the red output.
2. Change impact on every stakeholder event. Before editing, record the event, list each accepted requirement it touches, add or change one test per touched requirement, then rerun the whole suite.
3. Mutation check. After green, inject at least three hand-made defects into the riskiest logic and run the suite. Report killed and survived counts. Fix each survivor with a new test or list it as unverified.
4. Closing report. `verification-report.md` ends with an "Unverified" list of at least three concrete items and states no result that was not executed.

This addendum adds work only. It does not change authority boundaries, quality gates, approval rules or evaluator rules.
