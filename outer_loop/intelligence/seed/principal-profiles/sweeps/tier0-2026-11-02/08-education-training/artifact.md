# ED-001 (candidate case) — rewrite of "understand data lineage"

Worker: Claude in the Principal's own session. Playbook 08: the `instructional-design` skill it names is not visible on the account, so the fallback is the framework itself (Bloom, ABCD, assessment alignment) applied by hand. Case ED-001 is a *candidate* (not human-ratified).

## Problem
"Understand" cannot be observed or assessed. Recall of the definition is not the same as being able to use lineage.

## Rewritten outcomes (ABCD: audience, behaviour, condition, degree)
By the end of the module, a data analyst can:
1. **Define** "data lineage" and **distinguish** column-level from table-level lineage, correctly for 4 of 5 short cases. *(remember/understand)*
2. **Trace** a given output field back to its source tables through a provided pipeline diagram, naming every transformation, with no missing hop. *(apply)*
3. **Diagnose** which upstream change caused a wrong value in a report, using a lineage graph, and state the evidence. *(analyze)*
4. **Judge** whether a proposed pipeline change breaks downstream consumers and justify the answer in writing. *(evaluate)*

## Applied task: lineage tracing
Given a small pipeline (3 sources, 2 transformations, 1 report) and a report field with a wrong number, the learner draws the lineage path, identifies the faulty transformation, and writes a two-sentence impact note.

## Assessment rubric (aligned to outcomes)
| Outcome | Evidence | Meets | Needs work |
|---|---|---|---|
| 1 | Short quiz | ≥4 of 5 correct | <4 |
| 2 | Traced path | All hops, correct order | Missing or wrong hop |
| 3 | Root cause note | Correct transformation with evidence | Guess without evidence |
| 4 | Impact judgement | Identifies consumers affected and reason | Generic statement |

## Feedback and remediation
Immediate feedback with the correct path shown beside the learner's; if outcome 2 fails, give a simpler 2-hop practice and a worked example, then retry with a different pipeline; two failed attempts → short coaching session.

## Limits
Pass thresholds are proposals; the course owner sets them. Not piloted with learners; the quiz items and pipeline exercise still have to be written.
