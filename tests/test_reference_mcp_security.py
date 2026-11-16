from types import SimpleNamespace

import pytest

from outer_loop import mcp_roles
from outer_loop.runtime_guardrails import RuntimeGuardViolation


def test_reference_materialize_requires_builder_token_in_strict_mode(monkeypatch):
    from mcp.server.auth.middleware import auth_context

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    monkeypatch.setattr(auth_context, "get_access_token", lambda: None)
    with pytest.raises(RuntimeGuardViolation, match="STRICT_AUTH_REQUIRED"):
        mcp_roles.authorize_tool("reference_materialize")

    reviewer = SimpleNamespace(
        client_id="reviewer", scopes=["outer-loop", "factory-reviewer"]
    )
    monkeypatch.setattr(auth_context, "get_access_token", lambda: reviewer)
    with pytest.raises(RuntimeGuardViolation, match="REVIEWER_SCOPE_DENIED"):
        mcp_roles.authorize_tool("reference_materialize")

    builder = SimpleNamespace(
        client_id="builder", scopes=["outer-loop", "factory-builder"]
    )
    monkeypatch.setattr(auth_context, "get_access_token", lambda: builder)
    mcp_roles.authorize_tool("reference_materialize")
    assert mcp_roles.require_role("factory-builder") == "builder"


def test_reference_read_tools_are_available_to_reviewer(monkeypatch):
    from mcp.server.auth.middleware import auth_context

    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "strict")
    reviewer = SimpleNamespace(
        client_id="reviewer", scopes=["outer-loop", "factory-reviewer"]
    )
    monkeypatch.setattr(auth_context, "get_access_token", lambda: reviewer)
    for tool in (
        "reference_search",
        "reference_get",
        "reference_preview",
        "reference_evidence_bundle",
        "reference_related",
        "reference_review_history",
    ):
        mcp_roles.authorize_tool(tool)
