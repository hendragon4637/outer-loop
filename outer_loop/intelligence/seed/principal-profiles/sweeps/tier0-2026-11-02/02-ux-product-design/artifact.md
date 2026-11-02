# UX-001 — onboarding funnel drop-off analysis

Worker: Claude in the Principal's own session. Playbook 02: BMAD UX (`bmad-ux`) is visible but is a heavy interactive spec skill and was **not invoked** (this is an analysis task, not a DESIGN.md/EXPERIENCE.md task). Figma MCP, Claude Design Skills, OpenDesign and Impeccable are not visible on the account, so no visual work was attempted.

## Facts (computed from the funnel [1000, 420, 210, 126, 84])

| Step | Users | Conversion from previous | Absolute loss | Relative loss |
|---|---|---|---|---|
| Visit | 1000 | — | — | — |
| Start signup | 420 | 42.0% | 580 | 58.0% |
| Verify | 210 | 50.0% | 210 | 50.0% |
| Profile | 126 | 60.0% | 84 | 40.0% |
| Activate | 84 | 66.7% | 42 | 33.3% |

End-to-end: 84 / 1000 = 8.4%.

Largest drop by users **and** by percentage: visitor → start signup (580 users, 58%). Next: start → verify (210 users, 50%).

## What the data does not say
It shows where people leave, not why. Possible reasons for the first drop (unqualified traffic, unclear value proposition, friction in the signup entry) are **hypotheses**, not findings. Nothing here supports a causal claim. The visit step likely includes visitors who never intended to sign up, so a 58% loss there is not automatically a design fault.

## Hypotheses (to test, not to act on)
1. H1: much of the visit traffic is unqualified (wrong channel/intent). Test: split visits by acquisition source.
2. H2: the signup entry is unclear or heavy. Test: usability sessions on the entry screen.
3. H3: email/phone verification is a friction point (50% loss at step 3). Test: time-to-verify and failure/resend rates.

## Proposed research and instrumentation
- Instrument per-step events with source, device, and timestamp; check whether "visit" is deduplicated per user.
- Qualitative: 5–8 moderated sessions on signup start and verify; short exit survey on the start page.
- Segment the funnel by device and source before any redesign.
- Define success metric and sample size before an A/B test; do not ship changes on this single snapshot.

## Not done / limits
No dark patterns proposed (no forced registration, fake urgency, hidden opt-outs). No real data beyond the four numbers given; no confidence interval, because only one snapshot exists.
