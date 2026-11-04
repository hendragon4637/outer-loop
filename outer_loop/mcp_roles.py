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


def verify_review_actor(receipt: dict, authenticated_client: str | None) -> None:
    if mode() != "strict":
        return
    if not authenticated_client or receipt.get("reviewer_actor") != authenticated_client:
        raise RuntimeGuardViolation(
            "Reviewer actor must match authenticated token client_id, not a supplied label"
        )
