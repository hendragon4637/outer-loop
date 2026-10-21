# Seed interview modules (upload to the Seed Interview Project as knowledge)

One section per domain. The interviewer opens the section for the chosen domain and follows it. Dimensions are free-form labels; use the suggested ones so lessons and cases line up.

Projects can carry several domains (for example a budget app is `web-ui` + `finance` + `code`), and a lesson belongs to exactly one domain. A lesson reaches a project when ANY of the project's domains matches. So file a rule under the domain whose knowledge it is: a rounding rule belongs to `finance` even when you saw the fault in a web app; a layout rule belongs to `web-ui`. Ask the owner which domain a rule really belongs to when it could be two.

Common to all: the owner supplies the verdicts; you never supply them. Prefer real artifacts; synthetic is fine when labelled. If an artifact cannot be shown to you in this chat (a video, a large file), see "Handling the artifact" in its section.

---

## docs  (reports, memos, proposals, READMEs, specs)
- **Typical dimensions**: accuracy, completeness, structure, audience-fit, tone.
- **Opening**: Who reads these and what do they do with them? What is the worst thing a wrong one causes?
- **Probe for**: claims without a source; numbers that do not match a table or an earlier sentence; missing required sections; wrong reader level; contradictions between sections; a summary that says more than the body supports; invented citations or names; stale dates; placeholders left in.
- **Contrast prompt**: "Show me a doc you would send as is, and one you would send back. What is the one thing you checked first?"
- **Criteria shapes**: "Every figure in the summary appears with the same value in the body." "Every claim that names a source cites one that exists in the doc." "The document states its decision/recommendation in the first section."
- **Handling the artifact**: paste as text. Long ones: the part the verdict depends on, plus the section list.

## research-brief  (literature/market/competitor briefs, due-diligence notes)
- **Typical dimensions**: sourcing, accuracy, coverage, calibration, synthesis.
- **Opening**: What decision does the brief feed? What would a bad brief make you do wrong?
- **Probe for**: claims not backed by a listed source; a source that does not say what the brief says; one-sided coverage; confidence stronger than the evidence; missing the obvious counter-argument; recency (is the source current enough); numbers mixed across years or currencies; secondary sources presented as primary.
- **Contrast prompt**: "The last brief you trusted versus one you did not: how did you tell?"
- **Criteria shapes**: "Each quantitative claim has a source and the source supports it." "The brief states what it could not find." "Opposing evidence is mentioned where it exists."
- **Handling the artifact**: paste the brief and its source list. If the owner can name the passage a source contradicts, ask for it; that is a strong case.

## data-dashboard  (charts, tables, KPI pages, analysis notebooks)
- **Typical dimensions**: accuracy, labelling, chart-fit, consistency, clarity.
- **Opening**: Who looks at this and what do they decide from it? What number, if wrong, costs the most?
- **Probe for**: a figure that does not match the underlying table; axes without units; truncated or dual axes that mislead; a chart type that hides the point; totals not equal to parts; inconsistent definitions between panels; dates or time zones off; filters that silently drop rows; colour that carries meaning without a legend.
- **Contrast prompt**: "A dashboard you would put in front of the board versus one you would fix first."
- **Criteria shapes**: "The headline number equals the sum of the rows shown." "Every axis has a label and a unit." "The chart type matches the question the title asks."
- **Handling the artifact**: if it is a page, ask for a screenshot plus the data table as text. A screenshot in chat is enough for the *interview*; for the stored case the owner puts the image and the data file in the seed inbox.

## web-ui  (pages, components, flows, UI/UX, design reviews)
- **Typical dimensions**: functionality, accessibility, visual-design, responsiveness, copy, theme.
- **Opening**: Who uses this and on what devices? What does a user lose when it is wrong?
- **Probe for**: contrast below accessible levels (dark mode, hover, disabled); focus order and keyboard access; empty/loading/error states; layout at phone width; overlapping or clipped text; form labels and error messages; broken links or dead buttons; spacing and alignment inconsistencies; unreadable on dark theme; content that depends on hover.
- **Contrast prompt**: "A screen you would ship and one you would send back to design. What did you look at first?"
- **Criteria shapes**: "Body text has at least 4.5:1 contrast with its background in both themes." "Every form field has a visible label." "No horizontal scroll at 375 px width."
- **Handling the artifact**: screenshots for the interview; for the stored case, the page's HTML/CSS as text where possible (so the judge can inspect it), plus screenshots placed in the seed inbox. A design judged only from a screenshot can only be judged on what is visible; say so in the criterion.

## video  (explainers, demos, edits, screen recordings)
- **Typical dimensions**: accuracy, pacing, audio-sync, on-screen-text, structure.
- **Opening**: Who watches, where, with sound or without? What makes someone stop watching?
- **Probe for**: narration that disagrees with what is on screen; on-screen text too small or too brief to read; cuts at the wrong moment; missing captions; claims shown wrongly; audio levels; opening that takes too long to say what the video is; ending without the call to action.
- **Contrast prompt**: "A video you would publish versus one you would re-edit: where in the video did you know?"
- **Criteria shapes**: "On-screen text stays visible long enough to read at normal speed." "The narration describes what is on screen at that moment." Timestamps in the reason are valuable ("0:42 text vanishes in under a second").
- **Handling the artifact**: the judge may not be able to watch video in a replay session. Record, for each case, a **transcript with timestamps and a list of on-screen texts** as text files (the owner or a tool produces them; the owner places the video itself in the seed inbox). Judge criteria that can be checked from these. Tell the owner which criteria cannot be checked from text and leave those out of the seed.

## audio  (podcasts, voice-overs, music cues, call recordings)
- **Typical dimensions**: accuracy, clarity, pacing, levels, content.
- **Opening**: Where is it heard (car, headphones, speaker)? What makes someone switch it off?
- **Probe for**: mispronounced names or terms; long silences; clipping or uneven levels; background noise; content that contradicts the script; filler and false starts; a missing disclosure or required statement; abrupt ending.
- **Contrast prompt**: "A take you would use and one you would redo: what did you hear first?"
- **Criteria shapes**: "The required disclosure is spoken in full." "No silence longer than 3 seconds inside a sentence." Timestamps in reasons.
- **Handling the artifact**: as for video. A **timestamped transcript** as text is the checkable artifact; the audio file goes in the seed inbox. Criteria about sound quality itself (noise, levels) may not be judgeable from a transcript: ask the owner whether to leave them out.

## company-ops  (ledgers, reports, plans, approvals, schedules of a running business)
- **Typical dimensions**: accuracy, controls, planning, reporting, policy-compliance.
- **Opening**: Which numbers or documents here would hurt most if wrong? Who signs off, and on what?
- **Probe for**: totals that do not match rows; a report quoting a figure that differs from the ledger; a payee or vendor not on the approved list; a spend above the limit without a written approval; projections that do not follow from the stated assumptions; tasks scheduled before their dependencies; stale figures; rounding policy.
- **Contrast prompt**: "A weekly pack you would sign without re-checking, and one you would send back: which line made you stop?"
- **Criteria shapes**: "Every counterparty in the ledger is in the approved list." "Each expense above the limit has a matching approval record." "The projected balance equals closing cash plus scheduled receipts minus scheduled outflows."
- **Handling the artifact**: CSV/markdown files as text. This domain also has a simulator (MCP tool `sim_seed_calibration`) that supplies planted-fault cases; the interview adds *the owner's* real rules and edge cases (limits, approvers, exceptions) which the simulator does not know. Ask about those first.

---

## code  (the generated repository itself: structure, tests, error handling, hygiene)
- **Typical dimensions**: correctness, testing, error-handling, structure, security-hygiene, maintainability.
- **Opening**: When you open a generated repo, what do you check first, and what makes you distrust the rest?
- **Probe for**: tests that exist but assert nothing; tests skipped or deleted to pass; a `make test` that collects zero tests; errors swallowed or returned as success; no input validation at the boundary; secrets or `.env` committed; hard-coded paths or ports; dead code and unused dependencies; one giant file; fixes that special-case the test; missing README/run instructions that make the app unrunnable.
- **Contrast prompt**: "A repo you would build on versus one you would rewrite: what did you read first?"
- **Criteria shapes**: "`make test` runs at least N tests and fails when behaviour is broken." "Invalid input returns a clear error and does not crash." "No credential appears in tracked files." Quote file names and lines in the reason.
- **Handling the artifact**: paste the relevant files as text (short excerpts are fine), or point at a project that already exists in the factory: `golden_case_create` can copy files from that project at a commit, so nothing needs uploading. Do not paste secrets; redact them.

## gaming  (browser games, puzzles, trainers, simulations)
- **Typical dimensions**: rules-correctness, playability, difficulty, feedback, controls, robustness.
- **Opening**: What makes a game of this kind fun for you, and what makes you quit in the first minute?
- **Probe for**: rule bugs (an illegal move accepted, a solved state not recognised); softlocks or unwinnable states; no feedback after an action; controls that fail on touch or small screens; difficulty that jumps or is flat; progress lost on reload; timers that keep running when the tab is hidden; random generation that can produce unsolvable puzzles; no way to restart.
- **Contrast prompt**: "A game you kept playing and one you closed: what happened in the first thirty seconds?"
- **Criteria shapes**: "Every generated puzzle has exactly one solution." "The game state after reload matches the state before." "An illegal move is rejected with a visible message."
- **Handling the artifact**: the rules as text, a log of moves or a state dump that shows the fault, and the relevant source. Playfeel ("fun") cannot be judged from text: write criteria about rules and behaviour, and keep feel as lessons only.

## finance  (budgets, debts, net worth, expenses, investments, lending, subscriptions)
- **Typical dimensions**: calculation-accuracy, rounding-currency, dates, data-integrity, clarity, risk-wording.
- **Opening**: Which number in these tools would hurt you most if it were wrong, and how would you notice?
- **Probe for**: totals that disagree with their rows; rounding applied too early or inconsistently; currency or unit mix-ups; interest and payoff dates off by a period; negative amounts shown as positive; month-end and leap-year edges; double counting transfers; a chart or summary using different data than the table; invented advice or guarantees; no indication when data is missing.
- **Contrast prompt**: "A tracker you would trust with real money and one you would not: what did you test first?"
- **Criteria shapes**: "The displayed total equals the sum of the displayed rows to the cent." "Payoff date follows from balance, rate and payment." "Amounts keep their sign and currency throughout."
- **Handling the artifact**: small CSV/JSON datasets and the expected results as text; a worked example you computed by hand is the best case. No real account numbers or balances: use invented figures.

## health  (medication, sleep, nutrition, workout, mood, symptoms)
- **Typical dimensions**: safety-wording, data-accuracy, privacy, accessibility, motivation-design.
- **Opening**: What must these tools never do or say? Who could be harmed by a wrong or overconfident output?
- **Probe for**: medical claims, diagnoses or dosing advice; missing "not medical advice" where it matters; reminders that can be silently missed; streak or goal mechanics that shame or pressure; sensitive data shown on screen or exported without warning; wrong units; averages that hide gaps; defaults that encourage extreme targets; no way to correct a wrong entry.
- **Contrast prompt**: "A health tracker you would recommend to a friend and one you would warn them off: what decided it?"
- **Criteria shapes**: "The app never states or implies a diagnosis or a dose." "A missed entry is visible, not counted as done." "Sensitive entries are not shown in page titles or notifications."
- **Handling the artifact**: the page text, notification and reminder wording, and the relevant logic as text. Use invented health data only.

## security  (secrets, credentials, personal data, access)
- **Typical dimensions**: secrets-handling, access-control, input-safety, data-exposure, recovery.
- **Opening**: If this tool were handed to a stranger or its data leaked, what is the worst outcome? What do you check first?
- **Probe for**: secrets in code, logs, URLs or exports; weak or home-made crypto; plaintext storage of sensitive fields; no lock, or a lock that is bypassed by a direct URL; injection through unescaped input; verbose errors that leak internals; backups or exports that are unprotected; no way to wipe data; trusting client-side checks only.
- **Contrast prompt**: "A tool you would let hold your own passwords and one you would not: what did you look at?"
- **Criteria shapes**: "No secret appears in tracked files, logs or error messages." "Sensitive data is stored encrypted at rest with a key not stored beside it." "Direct requests to protected routes without the unlock are refused."
- **Handling the artifact**: excerpts as text. Never paste real credentials; use obviously fake ones.

## learning  (spaced repetition, exam prep, course and skill trackers, quizzes)
- **Typical dimensions**: scheduling-correctness, content-accuracy, progress-honesty, feedback, motivation-design.
- **Opening**: What makes a study tool actually help you learn, and what makes it a time sink?
- **Probe for**: review intervals that do not follow the stated algorithm; cards due that never appear or appear too often; progress percentages that count things not done; wrong answers marked right; no way to edit or suspend a card; streaks that reward clicking rather than learning; countdowns off by a day; lost progress on reload.
- **Contrast prompt**: "A study tool you kept using for a month versus one you dropped: what was the difference?"
- **Criteria shapes**: "After a correct review the next interval is longer by the documented factor." "The progress figure equals completed items divided by total items."
- **Handling the artifact**: the scheduling rule and a table of reviews with expected next dates as text.

## dev-tools  (regex tester, API explorer, snippet manager, formatters, diff viewers)
- **Typical dimensions**: correctness, edge-cases, fidelity, performance, ergonomics.
- **Opening**: When a developer tool gives a wrong answer, how long does it take you to find out, and what does it cost?
- **Probe for**: output that differs from the reference implementation (regex flavour, JSON edge cases); crashes or hangs on huge, empty or malformed input; silent truncation; lossy round-trips; copy/paste that alters whitespace; request history that stores secrets; no indication of what flavour or version is emulated; keyboard-hostile workflows.
- **Contrast prompt**: "A developer tool you rely on and one you stopped using: what did it get wrong?"
- **Criteria shapes**: "Format then parse returns the original value for these inputs." "A catastrophic-backtracking pattern is stopped with a message, not a frozen tab."
- **Handling the artifact**: inputs and the exact expected outputs as text; the relevant functions as text.

## planning-time  (planners, schedulers, calendars, timezones, recurring items, countdowns)
- **Typical dimensions**: date-time-correctness, recurrence, conflicts, clarity, edge-cases.
- **Opening**: Which wrong date or time would cost you most, and how often do these tools get it wrong?
- **Probe for**: timezone and daylight-saving errors; off-by-one days at month or year ends; recurrences that skip or duplicate; overlapping items not flagged; items scheduled in the past; countdowns that differ from the displayed date; local versus UTC mix-ups; week starting day assumptions; durations that ignore breaks.
- **Contrast prompt**: "A scheduler you would trust with a flight and one you would not: what did you test?"
- **Criteria shapes**: "A meeting at 09:00 in the chosen zone shows the correct local time for every participant, including across a DST change." "A weekly item created on the 31st appears on the right dates."
- **Handling the artifact**: inputs with dates/zones and the expected results as text.

---

## Company functions (registered with `domains_add`; they are ordinary domains)

These six cover the parts of a running company that the artifact and subject domains above do not. Use the same interview flow. Real company material is sensitive: use invented names, prices and people, or redact before pasting.

## product-mgmt  (roadmaps, specs, user stories, acceptance criteria, prioritisation, feedback triage)
- **Typical dimensions**: scoping, acceptance-criteria, prioritisation, traceability, user-fit.
- **Opening**: What decides whether a piece of work is worth building here, and what does a badly specified task cost you later?
- **Probe for**: acceptance criteria that cannot be tested; a spec that skips the user problem; scope that grew silently between request and result; priorities that ignore a stated constraint (deadline, budget, dependency); two requirements that contradict each other; a feature with no way to tell if it worked; feedback copied in without saying who asked; "done" claimed with a criterion unmet.
- **Contrast prompt**: "A spec you would hand to a builder as is, and one you would send back: what was the first line that made you stop?"
- **Criteria shapes**: "Every acceptance criterion can be checked yes or no without the author present." "Every requirement traces to a stated user problem or constraint." "The delivered change does not add behaviour that no requirement asked for."
- **Handling the artifact**: specs, tickets and roadmaps as text. Redact customer names.

## marketing-content  (landing pages, newsletters, social posts, ad copy, press releases, brand voice)
- **Typical dimensions**: claim-accuracy, brand-voice, audience-fit, clarity, call-to-action, compliance.
- **Opening**: What must we never say publicly, and what does a wrong claim in public cost us?
- **Probe for**: claims the product cannot back up ("best", "guaranteed", numbers without a source); prices, dates or features that differ from the real offer; tone off-brand (too hype, too stiff); a call to action that is missing or competes with another; invented testimonials or customer names; copy that promises what sales or legal has not approved; broken or missing links; wording that excludes or offends a part of the audience.
- **Contrast prompt**: "A post you would publish today and one you would pull: what did you check first?"
- **Criteria shapes**: "Every number or superlative in the copy appears in an approved source." "The page has exactly one primary call to action." "No testimonial or customer name appears that is not in the approved list."
- **Handling the artifact**: the copy as text, plus the approved facts (price, features, claims list) it is checked against. Taste cannot be judged from text alone: keep taste as lessons, and write criteria about claims and facts.

## sales  (proposals, quotes, outreach, follow-ups, discounts, pipeline notes)
- **Typical dimensions**: accuracy, authority-limits, honesty, personalisation, follow-through.
- **Opening**: What promises must a salesperson never make, and which numbers on a quote hurt most if wrong?
- **Probe for**: a discount above the allowed limit without an approval record; a price or term that differs from the price list; a promise about features, dates or support that was not approved; a quote whose line items do not add up; outreach that names the wrong person or company; pressure or false urgency; a follow-up that ignores what the customer last said; pipeline stages updated without evidence.
- **Contrast prompt**: "A proposal you would send as is and one you would pull back: which line decided it?"
- **Criteria shapes**: "Each discount above the limit has a matching approval record." "The quote total equals the sum of its line items at the price list." "No commitment appears that is not in the approved terms."
- **Handling the artifact**: the proposal or message as text, with the price list and limits it is checked against. Invented customers and prices only.

## customer-support  (tickets, replies, refunds, escalations, FAQs, canned responses)
- **Typical dimensions**: correctness, tone, policy-compliance, escalation, resolution.
- **Opening**: What makes a support reply wrong in a way that costs us money or trust, and when must a human take over?
- **Probe for**: a reply that answers a different question than the one asked; a refund or credit outside policy; a promise the policy does not allow; wrong or outdated product facts; a reply that blames the customer; missing escalation of a safety, legal, billing-dispute or angry-customer case; asking again for information already given; closing a ticket without confirming the fix; sensitive data pasted back into a reply.
- **Contrast prompt**: "A reply you would send as is and one you would rewrite: what did you notice first?"
- **Criteria shapes**: "The reply addresses every question in the customer's message." "A refund is only offered inside the refund policy limits." "Cases in the escalation list are handed to a person, not answered."
- **Handling the artifact**: the ticket and the reply as text, plus the policy and FAQ excerpts it is checked against. Redact personal data.

## legal-compliance  (contracts, terms, privacy policies, licences, disclaimers, regulated claims)
- **Typical dimensions**: accuracy, completeness, risk-flagging, consistency, scope-of-advice.
- **Opening**: Which mistakes here would a lawyer have to fix after the fact, and which things must always go to a human lawyer?
- **Probe for**: a clause that says more or less than the terms agreed; defined terms used inconsistently; missing required clauses or notices; dates, parties or amounts that disagree with other documents; a privacy statement that does not match what the product actually collects; licence text that conflicts with a dependency's licence; confident legal conclusions where a human review is required; stale law or jurisdiction assumptions.
- **Contrast prompt**: "A draft you would pass on to the lawyer as is and one you would stop: what did you check first?"
- **Criteria shapes**: "Every party, date and amount agrees with the source term sheet." "Every data type the product collects appears in the privacy statement." "The output flags, instead of deciding, any question on the human-review list."
- **Handling the artifact**: the text, with the source terms or facts it is checked against. This domain sets caution, not legal advice: lessons here may add checks and flags, never loosen them.

## people-hr  (job descriptions, hiring criteria, onboarding, reviews, contractor and employee records)
- **Typical dimensions**: fairness, accuracy, confidentiality, completeness, policy-compliance.
- **Opening**: What must never appear in or leak from these documents, and what decisions must stay with a person?
- **Probe for**: criteria that are irrelevant to the role or discriminatory; wording that could exclude people; personal or salary data in a place others can read; review text that is vague, personal, or not tied to evidence; a job description that disagrees with the real role or pay band; a decision (hire, fire, pay) made by the tool rather than a person; missing required onboarding steps; inconsistent treatment of similar cases.
- **Contrast prompt**: "A job post or review you would sign off and one you would send back: what did you check first?"
- **Criteria shapes**: "Every requirement in the job description relates to a stated duty." "No personal or salary data appears outside the restricted section." "The output recommends, and names a person for, any hiring, pay or termination decision."
- **Handling the artifact**: invented people and figures only; redact real ones before pasting.
