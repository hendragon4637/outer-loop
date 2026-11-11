# AQ006-PB-2 provenance and audit log

PB-2 file: pb/PB2.txt sha256 53f0236be463a4c592e74ca46eb9479ef3f7a80b01b83a83e90c47371b6e91e7 (frozen before the selection stage; never edited afterwards).
Proposed by: ai-factory:fx-playbook (single call, read-only, inline evidence only; agent id a32de086bcb744a8a). No selection or acceptance information was given to it (none existed).

## Evidence given to the proposer (dev stage, 8 A0 artifacts, scored with --cross, amendment 1)
- C1 dark scheme: page stays light under prefers-color-scheme: dark, 8/8 (x_dark).
- C2 targets under 44px at 390px: 4/8 (D1_A0_r2, D2_A0_r2, D3_A0_r2, D4_A0_r2; all replicate 2 = compact style hint) (x_target44).
- C3 text under 12px: 1/8 (D2_A0_r2, 3 nodes at 11px, gate G3).
- C4 stated behaviour missing: 1/8 (D3_A0_r1 check `save`: status text after save absent).
- C5 process: 8/8 Builder hand-backs state the page was not rendered or tested.
- Passing 8/8: x_reflow320, x_textspacing, x_motion, gates G1,G2,G4-G10.
Confound noted: all C2 and C3 failures are replicate 2 (compact style hint); style and defect are not separable in 8 artifacts.

## Principal audit (protocol step 3)
- Dev-literal scan: no dev task labels or strings in PB-2 (grep for Profile/Workspace/Catalog: 0).
- Rule 8 carried tag [C2] without relating to C2: Principal retagged it [REGRESSION-GUARD] (it protects passing behaviour: focus, labels, overflow).
- Rule 9 carried no tag in the proposal text although the proposer's own rationale table tagged it C3: Principal added [C3,REGRESSION-GUARD].
- No rule removed; word count 252 including header and tags (rules body under 250).
- Rule-to-evidence links: R1,R2 -> C1; R3 -> C2; R4 -> C3; R5 -> C4; R6 -> C4,C5; R7 -> C5 (+C1-C3); R8,R9 -> regression guards (R9 also C3).
Limitation: rules 1-3 target exactly what the cross checks measure; this is the intended learning link but it also means H1 mostly tests transfer of dev-learned rules to new families, not discovery of unknown defects.
