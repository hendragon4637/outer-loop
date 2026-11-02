# OP-001 — three-step line: arrivals 30/h; A 50/h, B 24/h, C 40/h

Worker: Claude in the Principal's own session. Playbook 11: the Anthropic productivity/small-business plugins, Camunda Modeler and PM4Py are not visible/installed; Lean/DMAIC were applied by hand. Fallback: a short queueing analysis.

## Facts from the numbers
- Line capacity is set by the slowest step. **B (24/h) is the bottleneck**; A (50/h) and C (40/h) have slack.
- Arrivals (30/h) exceed B's capacity (24/h) by 6/h. Utilisation of B at the arrival rate would be 30/24 = **125%**, which is over 100%, so B cannot keep up.
- Consequence: the queue in front of B grows without bound, roughly **+6 jobs per hour** (about 48 more after an 8-hour shift) until arrivals fall, B's rate rises, or work is turned away. Steady state does not exist at these rates.
- Output is at most 24/h, not 30/h. At that rate A runs at about 48% (24/50) and C at 60% (24/40) if work flows only as fast as B can pass it; at the 30/h arrival rate A would be 60% and C 75%.

## Caution: theoretical is not realised throughput
These are nominal rates. Realised throughput also depends on variability, setup/changeover, breakdowns, rework, shift breaks, blocking and starving between steps, and operator availability. The real bottleneck may differ from the nominal one and shift during the day.

## What to measure first (before changing anything)
1. Queue length and waiting time in front of each step, over several shifts.
2. Work in progress between steps; timestamps in/out per step.
3. Availability and downtime of B (and of A and C), plus the actual cycle-time distribution, not only the mean.
4. Rework and defect rates by step; arrival pattern (steady or bursty).

## Improvement options (by effort; each to be tested)
- Raise B's effective capacity: remove changeovers, add a parallel station, split B's work, offload a task to A or C, or cross-train operators.
- Control the load: release work to the line at no more than B's rate, so WIP does not pile up.
- Protect B: keep it from starving or being blocked (buffer before B), and prioritise its maintenance.
- If demand is a stable 30/h, B needs at least 30/h plus a margin (target below ~85% utilisation), e.g. about 36/h or more.

## Limits
Using only the three rates and the arrival rate; no variability data, so no queue-length forecast beyond the overload trend.
