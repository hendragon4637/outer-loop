# Alert catalogue

Code gathers facts, the LLM judges and explains, an allowlist limits actions. In assisted mode every state change is a proposal. In unattended mode an action executes only if its `requires` rails hold (otherwise it is downgraded to a proposal); actions marked `safe` only reduce activity and may run on any project.

| Situation | Detected by | Assisted action | Unattended action (pilot, rails green) |
|---|---|---|---|
| Run stuck past timeout | ol_snapshot: a run lock older than the wall-clock cap, or a stale lock | propose kill and requeue (`kill_run`, propose) | kill once, then escalate (a second sighting escalates) (`kill_run`, execute) |
| Repeated failures | ol_snapshot: circuit breaker open for a project | propose pause and a diagnosis note (`pause_project`, propose) | none; escalate (`notify_operator`, escalate) |
| ESCALATION observation | ol_snapshot: unhandled observation whose summary starts with ESCALATION | proposal (connector, skill or config) (`propose_change`, propose) | none; stays a proposal (`propose_change`, propose) |
| Scheduler non-success | list_triggers rows passed to ol_snapshot: an enabled task whose last run did not succeed | classify infra versus prompt (`classify_failure`, propose) | none; stays a proposal (`classify_failure`, propose) |
| Findings awaiting review | ol_snapshot: findings of the latest audit with no human review | rank Unknown and low-confidence first for morning review (`queue_morning_review`, propose) | none; stays a proposal (`queue_morning_review`, propose) |
| Kappa or TPR and TNR below bar | ol_snapshot: the last hold-out round failed its gate | freeze lesson acceptance (`freeze_lessons`, propose) | same (freezing only reduces activity) (`freeze_lessons`, execute) |
| Budget cap reached | ol_snapshot: a daily budget is spent | pause tasks (`pause_all`, propose) | pause tasks (`pause_all`, execute) |
| Backlog empty or stale | ol_snapshot: nothing to run, or the oldest todo is older than the staleness cap | propose drafting (`start_drafting`, propose) | start drafting (pilot project, rails green, fewer than 3 runs in flight) (`start_drafting`, execute) |

Allowed actions: `kill_run`, `pause_project`, `pause_all`, `freeze_lessons`, `start_drafting`, `queue_morning_review`, `classify_failure`, `propose_change`, `notify_operator`
