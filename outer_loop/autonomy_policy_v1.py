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

SCHEMA = "outer-loop-autonomy-policy.v2"
TIERS = ("experimental", "autonomous_low_risk", "protected")
SHA256 = re.compile(r"^[a-f0-9]{64}$")
# Never auto-mergeable regardless of what a (signed) policy lists.
FORBIDDEN_SEGMENTS = frozenset({".outer_loop", ".github", ".gitea", "deploy", "secrets", "outer_loop", "ops", ".gitattributes"})
MAX_LIFETIME = timedelta(days=30)
GATE_ID = "outer-loop-deterministic-gate"  # in-process deterministic evaluator; not an LLM, not a human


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


def manifest_sha256(criteria: list[dict[str, Any]]) -> str:
    """Hash of the frozen acceptance criteria (id + statement, order-independent)."""
    rows = sorted(({"id": c["id"], "statement": c["statement"]} for c in criteria), key=lambda r: r["id"])
    return hashlib.sha256(canonical({"criteria": rows})).hexdigest()


def validate_shape(policy: dict[str, Any]) -> None:
    """Advance authorization must fully describe what will be verified later."""
    checks = policy.get("criterion_checks")
    if not isinstance(checks, dict) or not checks or any(
            not isinstance(v, list) or not v or not all(isinstance(x, str) for x in v) for v in checks.values()):
        raise PolicyDenied("BAD_POLICY", "criterion_checks must map every criterion to an argv list")
    budget = policy.get("budget") or {}
    for key in ("max_runs", "max_repair_attempts"):
        if not isinstance(budget.get(key), int) or isinstance(budget.get(key), bool) or not 0 <= budget[key] <= 20:
            raise PolicyDenied("BAD_POLICY", f"budget.{key} must be an integer 0..20")
    if budget["max_runs"] < 1:
        raise PolicyDenied("BAD_POLICY", "budget.max_runs must be >= 1")
    ff = policy.get("frozen_files")
    if not isinstance(ff, dict) or not ff or any(not SHA256.fullmatch(str(v)) for v in ff.values()):
        raise PolicyDenied("BAD_POLICY", "frozen_files must be a non-empty map path -> sha256")
    for cid, argv in checks.items():  # a check must execute owner-frozen code, never builder-written tests
        text = " ".join(argv)
        if not any(p in text or p.removesuffix(".py").replace("/", ".") in text for p in ff):
            raise PolicyDenied("BAD_POLICY", f"check for {cid} does not run a frozen file")


def authorize_merge(signed: dict[str, Any] | None, *, project_id: str, manifest_sha256: str,
                    changed_paths: list[str], now: datetime | None = None) -> dict[str, Any]:
    """Advance authorization of a CLASS of work: project + frozen criteria + path scope + budget + expiry.

    It deliberately does NOT name a commit. The exact SHA is verified afterwards by the
    deterministic acceptance gate (acceptance_gate_v1) and pinned in the ledger.
    Raises PolicyDenied; never returns a soft PASS."""
    now = now or datetime.now(timezone.utc)
    policy = load_verified(signed, now=now)
    if datetime.fromisoformat(policy["expires_at"]) > now + MAX_LIFETIME:
        raise PolicyDenied("LIFETIME_TOO_LONG", "policy lifetime exceeds 30 day cap")
    if policy["tier"] == "experimental":
        raise PolicyDenied("TIER_NOT_AUTONOMOUS", "experimental never merges")
    if project_id not in (policy.get("projects") or []):
        raise PolicyDenied("PROJECT_NOT_ALLOWED", project_id)
    if not SHA256.fullmatch(manifest_sha256 or "") or policy.get("manifest_sha256") != manifest_sha256:
        raise PolicyDenied("MANIFEST_MISMATCH", "frozen criteria differ from the signed policy")
    validate_shape(policy)
    allowed = tuple(policy.get("allowed_path_prefixes") or ())
    if not allowed or not changed_paths:
        raise PolicyDenied("SCOPE_EMPTY", "no allowed prefixes or no changed paths")
    for raw in changed_paths:
        path = _norm(raw)
        if _forbidden(path):
            raise PolicyDenied("FORBIDDEN_PATH", path)
        if path in (policy.get("frozen_files") or {}):
            raise PolicyDenied("FROZEN_FILE_MODIFIED", path)
        if not _in_scope(path, allowed):
            raise PolicyDenied("PATH_OUT_OF_SCOPE", path)
    return {"policy_id": policy.get("policy_id"), "tier": policy["tier"], "policy": policy,
            "policy_sha256": hashlib.sha256(canonical(policy)).hexdigest()}
