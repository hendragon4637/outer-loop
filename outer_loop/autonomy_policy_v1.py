"""Owner-signed, versioned autonomy policy (default: no policy => deny).

The owner signs the policy offline with an Ed25519 private key. This process
only ever holds the PUBLIC key (OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE), so a
compromised Executor or controller cannot mint a policy. No env flag, prompt or
role label can substitute for a valid signature. Fail closed on every error.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any

SCHEMA = "outer-loop-autonomy-policy.v1"
TIERS = ("experimental", "autonomous_low_risk", "protected")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
# Never auto-mergeable regardless of what a (signed) policy lists.
FORBIDDEN_SEGMENTS = frozenset({".outer_loop", ".github", ".gitea", "deploy", "secrets", "outer_loop", "ops"})
MAX_LIFETIME = timedelta(hours=24)


class PolicyDenied(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(f"[{code}] {message}")
        self.code, self.message = code, message


def canonical(policy: dict[str, Any]) -> bytes:
    return json.dumps(policy, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sign(policy: dict[str, Any], private_key_pem: bytes) -> dict[str, Any]:
    """Owner-side helper (offline / tests). Never called by the controller."""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    key = load_pem_private_key(private_key_pem, password=None)
    return {"policy": policy, "signature_b64": base64.b64encode(key.sign(canonical(policy))).decode()}


def _pubkey():
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    path = os.environ.get("OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE", "")
    if not path:
        raise PolicyDenied("NO_OWNER_KEY", "OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE not set")
    try:
        return load_pem_public_key(Path(path).read_bytes())
    except (OSError, ValueError) as exc:
        raise PolicyDenied("NO_OWNER_KEY", f"owner public key unreadable: {type(exc).__name__}") from exc


def load_verified(signed: dict[str, Any] | None, *, now: datetime | None = None) -> dict[str, Any]:
    """Return the policy only if signature, schema, tier and expiry all verify."""
    from cryptography.exceptions import InvalidSignature
    if not isinstance(signed, dict) or not isinstance(signed.get("policy"), dict):
        raise PolicyDenied("NO_POLICY", "signed policy missing")
    policy = signed["policy"]
    try:
        _pubkey().verify(base64.b64decode(signed.get("signature_b64", ""), validate=True), canonical(policy))
    except InvalidSignature as exc:
        raise PolicyDenied("BAD_SIGNATURE", "owner signature invalid") from exc
    except (ValueError, TypeError) as exc:
        raise PolicyDenied("BAD_SIGNATURE", "owner signature malformed") from exc
    if policy.get("schema_version") != SCHEMA:
        raise PolicyDenied("BAD_SCHEMA", "unsupported policy schema")
    if policy.get("tier") not in TIERS:
        raise PolicyDenied("BAD_TIER", "unknown tier")
    try:
        expires = datetime.fromisoformat(str(policy.get("expires_at")))
    except ValueError as exc:
        raise PolicyDenied("EXPIRED", "expires_at missing or invalid") from exc
    if expires.tzinfo is None or expires <= (now or datetime.now(timezone.utc)):
        raise PolicyDenied("EXPIRED", "policy expired or lacks timezone")
    return policy


def _norm(path: str) -> str:
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise PolicyDenied("PATH_ESCAPE", f"unsafe path {path!r}")
    return p.as_posix()


def _forbidden(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return any(seg in FORBIDDEN_SEGMENTS for seg in parts) or any(
        seg.startswith(".env") or seg == ".gitlab-ci.yml" for seg in parts)


def _in_scope(path: str, allowed: tuple[str, ...]) -> bool:
    # Directory-boundary match: "docs/" admits docs/x, never docs_evil/x; a bare name is an exact file.
    return any(a and (path == a or (a.endswith("/") and path.startswith(a))) for a in allowed)


def authorize_merge(signed: dict[str, Any] | None, *, project_id: str, manifest_sha256: str,
                    run_id: str, head_sha: str, changed_paths: list[str],
                    now: datetime | None = None) -> dict[str, Any]:
    """Authorize an unattended merge. Raises PolicyDenied; never returns a soft PASS.
    The signed policy is bound to project, manifest, run and exact head SHA (no replay)."""
    now = now or datetime.now(timezone.utc)
    policy = load_verified(signed, now=now)
    if policy["tier"] != "autonomous_low_risk":
        raise PolicyDenied("TIER_NOT_AUTONOMOUS", f"tier {policy['tier']} never auto-merges")
    if datetime.fromisoformat(policy["expires_at"]) > now + MAX_LIFETIME:
        raise PolicyDenied("LIFETIME_TOO_LONG", "policy lifetime exceeds 24h cap")
    if project_id not in (policy.get("projects") or []):
        raise PolicyDenied("PROJECT_NOT_ALLOWED", project_id)
    if not SHA256.fullmatch(manifest_sha256 or "") or policy.get("manifest_sha256") != manifest_sha256:
        raise PolicyDenied("MANIFEST_MISMATCH", "frozen manifest hash differs from signed policy")
    if policy.get("run_id") != run_id or policy.get("head_sha") != head_sha:
        raise PolicyDenied("RUN_OR_SHA_MISMATCH", "policy is bound to a different run or commit")
    allowed = tuple(policy.get("allowed_path_prefixes") or ())
    if not allowed or not changed_paths:
        raise PolicyDenied("SCOPE_EMPTY", "no allowed prefixes or no changed paths")
    for raw in changed_paths:
        path = _norm(raw)
        if _forbidden(path):
            raise PolicyDenied("FORBIDDEN_PATH", path)
        if not _in_scope(path, allowed):
            raise PolicyDenied("PATH_OUT_OF_SCOPE", path)
    return {"policy_id": policy.get("policy_id"), "tier": policy["tier"], "head_sha": head_sha,
            "policy_sha256": hashlib.sha256(canonical(policy)).hexdigest()}
