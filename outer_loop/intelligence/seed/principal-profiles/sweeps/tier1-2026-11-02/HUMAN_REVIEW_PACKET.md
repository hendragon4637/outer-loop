# Human review packet — Tier 1 pilots (for Hendra)

1. **UX preference (required by the plan):** open `ux/variant-a.html` and `ux/variant-b.html` on a phone-width window. Which would you use one-handed? A = single form, B = amount-first keypad. Note anything that feels wrong; axe cannot judge feel.
2. **Software:** review `software/ratelimit.py` against `software/spec-token-bucket-rate-limiter/SPEC.md`. Questions: is "unsatisfiable cost returns False and `retry_after` None" the behaviour you want (open question in the spec)? Is the backwards-clock rule right?
3. **Data science:** `data-science/pilot.ipynb`. Is a permutation test plus a no-overlap check enough evidence of "no leakage" for you, given that patient-level duplicates cannot be checked?
4. **Research:** `research/critique.md`. Are the verification levels in `references.json` honest enough? Anything you want re-verified from a source I could not reach (publisher pages for Blyth 1972, Pearl 2014 journal version, Yule 1903 were not readable)?
5. **Overall:** accept that Tier 1 proves tasks and tools but not yet the Principal -> AI-device worker handoff?
