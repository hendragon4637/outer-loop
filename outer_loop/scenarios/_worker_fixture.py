"""Job targets for scenario 26 (run in a separate worker process via OUTER_LOOP_WORKER_EXTRA_TARGETS)."""
from __future__ import annotations

import time


def sleepy(*, seconds: float = 30.0, **_ignored) -> dict:
    time.sleep(float(seconds))
    return {"slept": seconds}


def quick(*, value: int = 1, **_ignored) -> dict:
    return {"value": value * 2}
