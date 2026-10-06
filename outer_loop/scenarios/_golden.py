"""
Shadow-run scoring for golden cases -- now a thin re-export. The real
implementation (score_one/score_cases/print_score_report, plus the real
`outer-loop golden run` entrypoint replay_golden_set) has moved to
golden_runner.py, the same "lifted from scenario-local to canonical" move
golden.py's own docstring describes for capture_golden_case. Re-imported
below, under their original names (score_golden_cases, _score_one,
print_score_report), so scenarios 1, 2, 3 & 11's existing calls don't
need to change at all.

capture_golden_case() -- the *other* half, building a GoldenCase dict
from a real run's own final task_spec + evaluation findings -- was
already lifted into golden.py before this module existed in its current
form; re-imported below for the same reason.
"""
from __future__ import annotations

from ..golden import capture_golden_case  # noqa: F401 -- re-exported
from ..golden_runner import score_one as _score_one  # noqa: F401 -- re-exported, old name
from ..golden_runner import score_cases as score_golden_cases  # noqa: F401 -- re-exported, old name
from ..golden_runner import print_score_report  # noqa: F401 -- re-exported
