# Qualified critique: Berkeley 1973 admissions and Simpson's paradox

Claims are tied to `claim_citation_map.json`; reference quality is in `references.json` (read / record / listing / secondhand). Numbers are from `reproduction.json`.

## What the reproduction shows (six largest departments, n = 4,526)
- Pooled: men 1,198 / 2,691 = 44.5% admitted; women 557 / 1,835 = 30.4% (pooled odds ratio, women vs men, 0.54). The sex totals match the R documentation exactly (C1).
- By department, women's rate is higher in 4 of 6 departments (A, B, D, F). Women were only 12% and 4% of applicants to A and B (the two highest-rate departments) but 65% and 67% of applicants to C and E (rates 37% / 34% and 28% / 24%) (C10, C3).
- Mantel-Haenszel common odds ratio (women vs men) = 1.11, 95% CI 0.94 to 1.30; the data do not distinguish it from 1 (C7). This is consistent with, though not identical to, Bickel et al.'s finding of no bias against women after department adjustment (C2), which used 85 departments, not six.
- **The common-odds-ratio assumption fails**: Breslow-Day chi-square = 18.8 on 5 df, p about 0.002. Department A drives this (women 82% vs men 62%); without A the odds ratio is 0.97 (0.82 to 1.15). A single adjusted number hides real between-department differences.

## Limits that the headline story skips
1. **Six departments are not the study.** Bickel et al. covered 101 departments (12,763 applications, 8,442 men and 4,321 women; 44% vs 35%). The six-department subset has a different pooled gap (44.5% vs 30.4%). Conclusions about "Berkeley" cannot be drawn from the subset alone (C1).
2. **Department is a choice, so adjusting for it is a causal decision, not a statistical one.** If women's choice of department was itself shaped by unequal treatment earlier, then conditioning on department can hide that bias (C8, inference from R3 and R4; no single source says this about Berkeley). Pearl's reading (R3) says the answer depends on the causal diagram; Armistead (R4) argues third variables can inform the analysis whether or not they are causal, so neither table is automatically right. The data here cannot choose between those readings.
3. **Applicant qualifications are absent.** Nothing here measures applicant strength; equal admission rates by department do not show equal treatment of equally qualified applicants.
4. **Rates are rounded in the cross-check source.** The per-department counts were checked against rounded percentages (D2), not against an official count table; the sex totals are exact (D1).
5. **Source quality is uneven.** Ten references were examined: four were read (R1, R2, R3, R6), five only as records or abstracts (R4, R5, R7, R8, R10), and one (R9) only as a bibliography listing. Where content was not read, the claim map says so; the claims that rest on unread sources are marked, and none of the main findings (C1, C2, C3, C7) depends on them.
6. **Historical attribution.** Yule (1903, R7) is associated with the phenomenon in the literature, but only his record was seen, so this report does not assert what the paper says.
7. **The kidney-stone example is not reproduced.** The BMJ abstract (R8) gives overall success rates only; the stone-size strata needed to show a reversal were not available, so no reversal is claimed from it.

## Conclusion that is supported
The pooled gap against women is real in the data but is explained arithmetically by women applying to harder departments; adjusting for department leaves no detectable disadvantage for women in this subset, with one strongly heterogeneous department. Whether that means "no discrimination" is a causal question the data cannot settle.
