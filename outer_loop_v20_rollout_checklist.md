# Tomorrow's checklist: roll out v20, stand up both paths, start producing real data

Goal for the day: get `outer_loop_v20.zip` actually live on the AI
device, finish the one-time setup around it, prove both the existing
opencode path and the new cloud-session path work end to end, and start
generating real reviews/findings so the calibration loop has something
real to calibrate against. Ordered so each step only depends on the
ones above it.

Full detail for anything terse below lives in
`outer_loop_cloud_integration_setup_guide.md` (shipped inside the v20
zip) — this checklist is the short version to work from.

---

## 1. Deploy v20

- [ ] Pull/copy the updated `outer_loop/` package onto the AI device
- [ ] Restart whatever process runs `outer_loop.mcp_server` (or restart
      Claude Desktop, if that's what launches the stdio subprocess)
- [ ] Refresh the MCP tool list (`RefreshMcpTools`, or reopen the
      conversation / toggle the connector)
- [ ] Confirm the new tools showed up: `northstar_audit_submit_findings`,
      `promote_from_github`; new CLI commands `outer-loop northstar
      audit-submit-findings`, `outer-loop promote-from-github`

## 2. Re-run the test suite on the real device (not just the sandbox)

- [ ] `PYTHONPATH=. python3 -m outer_loop.scenarios.run_all` from the
      real `outer_loop` checkout on the AI device — confirm all 20
      scenarios still pass there, not just in the dev sandbox this was
      built in

## 3. One-time setup: firewall

- [ ] Open the fixed port range on the AI device's firewall, LAN only
      — never the public internet (ufw/firewalld/iptables/pf commands
      are all in the setup guide, section 1)
- [ ] Write down the AI device's LAN address/hostname somewhere durable
      — nothing in the code resolves this automatically, and it has to
      be handed to a cloud session by hand each time one needs to
      reach a live artifact

## 4. One-time setup: GitHub mirror

- [ ] Create a GitHub token (fine-grained: Administration R/W +
      Contents R/W, or classic: `repo` scope)
- [ ] Decide owner: an org (`OUTER_LOOP_GITHUB_OWNER=<org>`) or your own
      account (leave unset)
- [ ] Set `OUTER_LOOP_GITHUB_TOKEN` (and `OUTER_LOOP_GITHUB_OWNER` if
      using an org) wherever the MCP server/CLI process runs, restart
      it
- [ ] Smoke test: `outer-loop init a-smoke-test-project` → confirm a
      new private repo shows up on GitHub under the right owner

## 5. Decide the port range (optional)

- [ ] Only if you want something other than the 5000-5999 default: set
      `OUTER_LOOP_PORT_RANGE_START`/`_END` to match whatever you opened
      in step 3, restart the process

## 6. E2E dry run — BEFORE setting up any scheduler

Do this by hand once, on one real (or disposable test) project, to
prove the wiring actually works before trusting it to run
unattended. Both paths, so you have a fallback if opencode's limit
gets hit again mid-cycle:

- [ ] **Existing opencode path** (once today's usage limit resets):
      run one full `run_bootstrap_cycle`/auto-eval-plan cycle on a
      project the normal way, confirm it still produces a real audit
      with real findings
- [ ] **New cloud-session path**: on a project with a
      `method="use-cloud-browser"` criterion in its compiled plan,
      walk through `run_make_target` (run → ready) → browse the live
      artifact over the LAN → `run_make_target` (stop) →
      `northstar_audit_submit_findings` by hand, through a Claude
      session. Confirm the findings land in `audits/<id>/findings.json`
      on master, same as any other audit.
- [ ] **GitHub inner-loop path**: clone a project's GitHub mirror,
      branch `inner-loop/<project_id>/<label>`, make one real change,
      push, then `promote-from-github` it back — confirm it actually
      lands on Gitea's master and gets mirrored back out to GitHub

## 7. Only after step 6 passes: set up the scheduler

- [ ] Decide what the scheduled task should actually do each time it
      fires — e.g. check for projects with a pending/due audit, kick
      one off, and report findings back — rather than something
      open-ended
- [ ] Create it as a proper scheduled task (not a local/in-process
      cron) so it survives independent of any one session being open
- [ ] Note: this is an *operational* scheduler — "run audits on a
      schedule" — not the self-directing standing-goals loop from the
      AI-society brainstorm doc. That's a later, separate, explicitly
      gated step — don't conflate the two

## 8. Start producing real reviews — the actual calibration input

This is the point of today: get past fake-evaluator scenarios and
start generating data a real calibration cycle can run on.

- [ ] Pick 1-2 real projects and actually run audits against them for
      real (not scenario fixtures)
- [ ] Review the real findings — `findings_review_run` /
      `findings_review_audit`, with `reasoning_agree` set honestly on
      each one (not left blank by default) — this is the signal
      everything downstream depends on
- [ ] Capture the clean disagreements as golden cases
      (`golden_capture_from_review_*`)
- [ ] Distill at least one real correction into a policy lesson
      (`policy_add`), confirm it's retrievable (`policy_retrieve`)
- [ ] Once there's more than a couple of golden cases: run `golden_run`
      before/after a real change and check `calibration_diff` — this is
      the first real (not scenario) data point on whether the
      convergence claim from the brainstorm doc actually holds up

## 9. Close the loop back to the brainstorm doc

- [ ] Nothing to do yet — just a flag: once step 8 has run for a few
      real cycles, that's the evidence the AI-society doc's "point 1
      and point 2 validated" gate is waiting on. Re-check in
      periodically rather than assuming it's settled after one good
      cycle.
