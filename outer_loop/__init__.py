try:
    from dotenv import load_dotenv

    # Auto-load .env (searched upward from the current working directory)
    # so the CLI, scenarios, and Python API all pick up OUTER_LOOP_* and
    # provider keys without manual `source .env`. Real environment variables
    # still take precedence (override=False). Must run before any other
    # local import -- llm.py reads OUTER_LOOP_PROVIDER/MODEL at import time.
    load_dotenv(override=False)
except ImportError:  # python-dotenv is a declared dependency; be lenient anyway
    pass

from . import backlog_graph
from . import northstar_graph
from . import review
from .graph import (
    build_checkpointer,
    build_graph,
    init_project,
    is_paused,
    pending_interrupt,
    pending_task_spec,
    resume_evaluation_plan,
    resume_run,
    start_run,
)
from .status import describe_backlog_status, describe_status, get_backlog_status, get_status

__all__ = [
    "backlog_graph",
    "build_checkpointer",
    "build_graph",
    "describe_backlog_status",
    "describe_status",
    "get_backlog_status",
    "get_status",
    "init_project",
    "is_paused",
    "northstar_graph",
    "pending_interrupt",
    "pending_task_spec",
    "resume_evaluation_plan",
    "resume_run",
    "review",
    "start_run",
]
