"""
Data routing for free / trial model endpoints (Level 7 plan, Gate 0 item 12).

Some free endpoints may train on, log, or retain prompts. Projects carry a
data class and this module refuses to launch an unattended agent on a
model that is not allowed for that class.

Data classes (``OUTER_LOOP_DATA_CLASS`` in the project's ``.env``, else
``OUTER_LOOP_DEFAULT_DATA_CLASS``, else ``internal``):

  public      anything goes.
  internal    models that may train on or log prompts are refused.
  restricted  only models the operator has explicitly confirmed as
              zero-retention (``OUTER_LOOP_ZERO_RETENTION_MODELS``,
              comma-separated) are allowed; unknown models are refused.

The built-in registry below comes from opencode's published Zen data-
handling list (checked 2026-10-19, https://opencode.ai/docs/zen/): Big
Pickle, LL Alpha Free, Exo Free, MiMo-V2.6-Flash Free and MiMo-V2.5 Free
may use data for model improvement; NVIDIA free endpoints are trial-only
and logged; Beam Free is not trained on but kept 30 days. That list
changes -- re-check it, and extend via ``OUTER_LOOP_EXTRA_RISKY_MODELS``
(``pattern=may_train|logged|retained``, comma-separated). The plan's four
"zero-retention" model names were NOT verified and are deliberately not
hard-coded as safe: confirm them yourself, then list them in
``OUTER_LOOP_ZERO_RETENTION_MODELS``.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

PUBLIC, INTERNAL, RESTRICTED = "public", "internal", "restricted"
DATA_CLASSES = (PUBLIC, INTERNAL, RESTRICTED)

MAY_TRAIN, LOGGED, RETAINED, UNKNOWN, OK = "may_train", "logged", "retained", "unknown", "ok"

# substring patterns (matched against the lower-cased, [^a-z0-9.] -> '-' model id)
_BUILTIN_RISKY: dict[str, str] = {
    "big-pickle": MAY_TRAIN,
    "ll-alpha": MAY_TRAIN,
    "exo-free": MAY_TRAIN,
    "mimo-v2-6-flash-free": MAY_TRAIN,
    "mimo-v2.6-flash-free": MAY_TRAIN,
    "mimo-v2-5-free": MAY_TRAIN,
    "mimo-v2.5-free": MAY_TRAIN,
    "nvidia": LOGGED,
    "beam-free": RETAINED,
}


class DataRoutingRefusal(Exception):
    """The model is not allowed for the project's data class."""


def _norm(model_id: str) -> str:
    return re.sub(r"[^a-z0-9.]+", "-", (model_id or "").lower()).strip("-")


def _extra_risky() -> dict[str, str]:
    out: dict[str, str] = {}
    for item in filter(None, (x.strip() for x in os.environ.get("OUTER_LOOP_EXTRA_RISKY_MODELS", "").split(","))):
        if "=" in item:
            pat, kind = item.split("=", 1)
            out[_norm(pat)] = kind.strip() or MAY_TRAIN
    return out


def _zero_retention() -> list[str]:
    return [_norm(x) for x in os.environ.get("OUTER_LOOP_ZERO_RETENTION_MODELS", "").split(",") if x.strip()]


def classify_model(model_id: Optional[str]) -> str:
    """'may_train' | 'logged' | 'retained' | 'ok' (operator-confirmed
    zero-retention) | 'unknown' (not in any list)."""
    if not model_id:
        return UNKNOWN
    m = _norm(model_id)
    if any(z and z in m for z in _zero_retention()):
        return OK
    for pat, kind in {**_BUILTIN_RISKY, **_extra_risky()}.items():
        if pat in m:
            return kind
    return UNKNOWN


def project_data_class(base_dir: Path, project_id: str) -> str:
    env = Path(base_dir) / "workspace" / project_id / ".env"
    if env.is_file():
        for line in env.read_text().splitlines():
            if line.strip().startswith("OUTER_LOOP_DATA_CLASS="):
                v = line.split("=", 1)[1].strip().lower()
                if v in DATA_CLASSES:
                    return v
    v = os.environ.get("OUTER_LOOP_DEFAULT_DATA_CLASS", INTERNAL).lower()
    return v if v in DATA_CLASSES else INTERNAL


def agent_model(opencode_config: Path, agent: str) -> Optional[str]:
    """The model an opencode agent will use: OUTER_LOOP_OPENCODE_MODEL (an
    operator override) > agent.<name>.model > top-level model. None if the
    packaged config does not pin one (opencode then uses the operator's
    global default, which this module cannot see)."""
    if os.environ.get("OUTER_LOOP_OPENCODE_MODEL"):
        return os.environ["OUTER_LOOP_OPENCODE_MODEL"]
    try:
        cfg = json.loads(Path(opencode_config).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return ((cfg.get("agent") or {}).get(agent) or {}).get("model") or cfg.get("model")


def check(model_id: Optional[str], data_class: str) -> tuple[bool, str]:
    """(allowed, reason)."""
    kind = classify_model(model_id)
    label = model_id or "(model not pinned in config)"
    if data_class == PUBLIC:
        return True, "public data"
    if kind == OK:
        return True, f"{label} is operator-confirmed zero-retention"
    if kind in (MAY_TRAIN, LOGGED, RETAINED):
        return False, f"{label} is {kind.replace('_', ' ')} and project data class is {data_class}"
    # unknown model
    if data_class == RESTRICTED:
        return False, f"{label} is not on OUTER_LOOP_ZERO_RETENTION_MODELS and project data class is restricted"
    return True, f"{label} has no known retention risk (data class {data_class})"


def enforce(base_dir: Path, project_id: str, agent: str, opencode_config: Path) -> None:
    """Raise DataRoutingRefusal unless the agent's model may see this
    project's data. Skipped when OUTER_LOOP_DATA_ROUTING_DISABLED=1."""
    if os.environ.get("OUTER_LOOP_DATA_ROUTING_DISABLED") == "1":
        return
    dc = project_data_class(base_dir, project_id)
    ok, why = check(agent_model(opencode_config, agent), dc)
    if not ok:
        raise DataRoutingRefusal(f"data routing refused for {project_id!r} agent {agent!r}: {why}")
