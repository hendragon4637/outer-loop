"""
Langfuse score posting and label export (Level 7 plan, Gate 0 item 13).

Langfuse stays an *optional* dependency: this module talks to its public
REST API with ``urllib`` so scores can be posted from any process (a
scheduled session, a CLI call, a terminal graph node) with no SDK, and
every function is a silent no-op unless ``LANGFUSE_PUBLIC_KEY`` and
``LANGFUSE_SECRET_KEY`` are set. Git stays canonical: a score posted here
is an *index* of facts already committed under ``.outer_loop/``; losing
Langfuse loses nothing.

Verified against the Langfuse docs (checked 2026-10-19): ``POST
/api/public/scores`` accepts ``name``, ``value``, ``traceId``,
``dataType`` (NUMERIC | BOOLEAN | CATEGORICAL), ``comment`` and
``configId``, and the trace does not have to exist yet. Whether a given
self-hosted version also has Score Analytics (Cohen's kappa) is not
stated by Langfuse and must be checked on the deployed version.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Optional


def run_trace_id(thread_id: str) -> str:
    """Deterministic 32-hex trace id for a run/audit thread ("<project>/run-N").
    Same input -> same id in every process, so scores can be posted without
    first looking the trace up."""
    return hashlib.sha256(thread_id.encode("utf-8")).hexdigest()[:32]


def enabled() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))


def _host() -> str:
    return (os.environ.get("LANGFUSE_HOST") or os.environ.get("LANGFUSE_BASE_URL") or "https://cloud.langfuse.com").rstrip("/")


def build_score_payload(
    name: str,
    value: Any,
    *,
    trace_id: str,
    comment: str = "",
    data_type: Optional[str] = None,
    config_id: Optional[str] = None,
    observation_id: Optional[str] = None,
    environment: Optional[str] = None,
) -> dict[str, Any]:
    if data_type is None:
        data_type = "BOOLEAN" if isinstance(value, bool) else ("NUMERIC" if isinstance(value, (int, float)) else "CATEGORICAL")
    if data_type == "BOOLEAN":
        value = 1 if value in (True, 1, "1", "true", "True") else 0
    payload: dict[str, Any] = {"name": name, "value": value, "traceId": trace_id, "dataType": data_type}
    if comment:
        payload["comment"] = comment[:2000]
    if config_id:
        payload["configId"] = config_id
    if observation_id:
        payload["observationId"] = observation_id
    if environment:
        payload["environment"] = environment
    return payload


def post_score(payload: dict[str, Any], *, timeout: float = 5.0) -> dict[str, Any]:
    """POST one score. Returns {"ok": bool, ...}; never raises (observability
    must not fail a run)."""
    if not enabled():
        return {"ok": False, "skipped": "langfuse not configured"}
    token = base64.b64encode(
        f"{os.environ['LANGFUSE_PUBLIC_KEY']}:{os.environ['LANGFUSE_SECRET_KEY']}".encode()
    ).decode()
    req = urllib.request.Request(
        f"{_host()}/api/public/scores",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Basic {token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - host is operator config
            body = resp.read().decode() or "{}"
            return {"ok": True, "status": resp.status, "body": json.loads(body) if body.startswith("{") else body}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "error": exc.read().decode()[:500]}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def score_run_outcome(project_id: str, run_number: Optional[int], outcome: str, detail: str = "") -> dict[str, Any]:
    thread_id = f"{project_id}/run-{run_number}"
    payload = build_score_payload(
        "run_outcome", outcome, trace_id=run_trace_id(thread_id), comment=detail, data_type="CATEGORICAL"
    )
    return post_score(payload)


def score_finding_review(
    project_id: str, scope_id: str, criterion_id: str, *, judge_passed: Optional[bool], human_passed: Optional[bool], reviewer: str = "human"
) -> list[dict[str, Any]]:
    """Post the judge's verdict and the human label for one criterion as two
    scores on the same trace, so Langfuse can compute agreement. ``None``
    (unknown) is posted as the categorical value 'unknown', never coerced."""
    trace = run_trace_id(f"{project_id}/{scope_id}")

    def cat(v: Optional[bool]) -> str:
        return "unknown" if v is None else ("pass" if v else "fail")

    out = []
    for name, v in ((f"judge/{criterion_id}", judge_passed), (f"{reviewer}/{criterion_id}", human_passed)):
        out.append(post_score(build_score_payload(name, cat(v), trace_id=trace, data_type="CATEGORICAL")))
    return out


def export_labels(reviews: Iterable[dict[str, Any]], out_path: Path) -> int:
    """Write FindingReview-shaped dicts as JSONL (one label per line) for
    Langfuse annotation queues / spreadsheets. Returns the line count."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with out_path.open("w") as fh:
        for r in reviews:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
            n += 1
    return n
