# Seed interview modules (upload to the Seed Interview Project as knowledge)

One section per domain. The interviewer opens the section for the chosen domain and follows it. Dimensions are free-form labels; use the suggested ones so lessons and cases line up.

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
- **Handling the artifact**: CSV/markdown files as text. This domain also has a simulator (`outer-loop sim seed-calibration`) that supplies planted-fault cases; the interview adds *the owner's* real rules and edge cases (limits, approvers, exceptions) which the simulator does not know. Ask about those first.
