# Factory E2E Canary
Implement ONLY `canary.py:normalize_tags`; leave tests, Makefile and policy frozen.
No package installs, outbound network, credentials, GUI, or service restarts.
Run `make test` and commit only the implementation. Use native Claude workflow
(no specialized playbook), with real Builder/Tester/Internal Reviewer subagents,
and produce the required structured OUTER_LOOP_REPORT. Self-PASS is NOT acceptance.
