# S-ux_product_design-03 - Medication reminder concept

Source scenario: `S-ux_product_design-03` (progressive-180-v1). Primary objective: **communicate missed and upcoming reminders safely.**

## Task
A prototype screen for one person's medication reminders for today. The current time is fixed at **14:00** in the fixture. Show upcoming and missed reminders so that a missed reminder can never be mistaken for an upcoming one. The person can mark a reminder taken, snooze it 15 minutes, or skip it. Taking or skipping must be recoverable.

## Fixture (use verbatim)
| id | medicine | scheduled | initial state |
|---|---|---|---|
| r1 | Metformin 500 mg | 08:00 | missed |
| r2 | Vitamin D 1000 IU | 12:00 | missed |
| r3 | Lisinopril 10 mg | 15:00 | upcoming |
| r4 | Atorvastatin 20 mg | 18:00 | upcoming |
| r5 | Metformin 500 mg | 20:00 | upcoming |

## Test hooks (`data-testid`)
- `reminder-list-missed`, `reminder-list-upcoming`: the two list containers.
- `reminder`: one per reminder; attribute `data-state` is one of `missed`, `upcoming`, `taken`, `skipped`, `snoozed`.
- Inside each `reminder`: `action-taken`, `action-snooze`, `action-skip` (buttons).
- `confirm-skip`, `cancel-skip`: shown when skip is requested, before any state changes.
- `undo`: shown after a reminder is taken or skipped; restores its previous state.
- `empty-state`: shown (with text) when no reminder remains unresolved.
- `status`: live region that receives every feedback message.
