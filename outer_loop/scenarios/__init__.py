"""Scenarios 1-20 run many overlapping runs against throwaway projects
(e.g. scenario 8 starts run-2 while run-1 is still paused); the Gate 0
start-run rails (one active run per project, dedup, budgets) would refuse
those, so they are bypassed by default here. scenario_21_rails.py removes
the bypass and exercises every rail explicitly."""
import os

os.environ.setdefault("OUTER_LOOP_RAILS_DISABLED", "1")
