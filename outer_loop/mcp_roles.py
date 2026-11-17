"""Per-request strict MCP identity guard.

The HTTP MCP transport authenticates its token through FastMCP; stdio
has no bearer identity. Only the token verifier can assign a client role.
A claimed session ID in request JSON is never an authentication mechanism.
"""
from __future__ import annotations

from .runtime_guardrails import RuntimeGuardViolation, mode


def require_role(role: str) -> str | None:
    if mode() != "strict":
        return None
    from mcp.server.auth.middleware.auth_context import get_access_token
    token = get_access_token()
    if token is None:
        raise RuntimeGuardViolation(
            "STRICT_AUTH_REQUIRED: authenticated HTTP MCP token required; "
            "stdio and unauthenticated calls cannot submit protected work"
        )
    if role not in token.scopes:
        raise RuntimeGuardViolation(f"STRICT_ROLE_REQUIRED: missing role {role}")
    if not token.client_id:
        raise RuntimeGuardViolation("STRICT_AUTH_REQUIRED: authenticated client ID missing")
    return token.client_id


# Tools whose authorization must NOT depend on OUTER_LOOP_RUNTIME_GUARDS.
# They hand protected original bytes to a caller, so an authenticated
# builder identity is required on every transport. stdio has no bearer
# identity and therefore can never call them (no non-strict fallback).
ALWAYS_AUTHENTICATED_TOOLS = frozenset({"reference_materialize"})


def require_authenticated_role(role: str) -> str:
    """Mode-independent role check; returns the authenticated client_id."""
    from mcp.server.auth.middleware.auth_context import get_access_token
    token = get_access_token()
    if token is None:
        raise RuntimeGuardViolation(
            "AUTH_REQUIRED: authenticated HTTP MCP token required; "
            "stdio and unauthenticated callers cannot use this tool in any mode"
        )
    if role not in token.scopes:
        raise RuntimeGuardViolation(f"ROLE_REQUIRED: missing role {role}")
    if not token.client_id:
        raise RuntimeGuardViolation("AUTH_REQUIRED: authenticated client ID missing")
    return token.client_id


def verify_review_actor(receipt: dict, authenticated_client: str | None) -> None:
    if mode() != "strict":
        return
    if not authenticated_client or receipt.get("reviewer_actor") != authenticated_client:
        raise RuntimeGuardViolation(
            "Reviewer actor must match authenticated token client_id, not a supplied label"
        )


# Reviewer authentication must not grant access to the rest of the factory.
# Tool names are the Python registered names, not model-generated aliases.
REVIEWER_ALLOWED_TOOLS = frozenset({
    "run_submit_external_review",
    "northstar_audit_submit_findings",
    "run_status",
    "northstar_audit_status",
    "list_projects",
    "capability_list",
    "capability_status",
    "capability_artifact_lineage",
    "real_project_learning_candidates",
    "real_project_learning_attach_findings",
    "reference_search",
    "reference_get",
    "reference_preview",
    "reference_evidence_bundle",
    "reference_related",
    "reference_review_history",
})


def authorize_tool(tool_name: str) -> None:
    """Central strict-mode per-tool permission gate for HTTP MCP requests.

    In stdio get_access_token() returns None; protected builder/reviewer
    submission tools still fail closed via require_role(). For HTTP,
    reviewer credentials cannot invoke unrelated admin/build/write tools.
    """
    from mcp.server.auth.middleware.auth_context import get_access_token
    token = get_access_token()
    if token is None and tool_name in ALWAYS_AUTHENTICATED_TOOLS:
        prefix = "STRICT_" if mode() == "strict" else ""
        raise RuntimeGuardViolation(
            f"{prefix}AUTH_REQUIRED: {tool_name} requires an authenticated builder token in every mode and transport"
        )
    if token is None:
        if mode() == "strict" and tool_name in {"run_resume", "run_submit_external_review", "northstar_audit_submit_findings", "capability_execute", "real_project_learning_attach_findings", "reference_materialize"}:
            raise RuntimeGuardViolation("STRICT_AUTH_REQUIRED: protected lifecycle mutation requires HTTP token")
        return
    scopes = set(token.scopes)
    if "factory-reviewer" in scopes:
        if "factory-builder" in scopes:
            raise RuntimeGuardViolation("MCP role conflict: builder and reviewer scopes cannot be combined")
        if tool_name not in REVIEWER_ALLOWED_TOOLS:
            raise RuntimeGuardViolation(f"REVIEWER_SCOPE_DENIED: {tool_name}")
    if "factory-builder" in scopes and tool_name in {"run_submit_external_review", "northstar_audit_submit_findings", "real_project_learning_attach_findings"}:
        raise RuntimeGuardViolation(f"BUILDER_SCOPE_DENIED: {tool_name}")
