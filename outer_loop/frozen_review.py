"""FR-001: independently authenticated frozen-artifact review.

Trust model (details and residual risks: docs/FR-001_frozen_review.md)
----------------------------------------------------------------------
The Principal/builder shell on the AI device is effectively root, so no
secret stored or processed on this host can be hidden from it. Therefore
identity is established with OpenSSH signatures (``ssh-keygen -Y``) made on
the reviewer's / owner's OWN machine. The device holds PUBLIC keys only, in a
registry of ``allowed_signers`` files. Authenticated identity is derived
exclusively from the verified signature; a principal name, session id or
"actor" supplied in a payload is never trusted on its own.

Reviewing never rebuilds and never touches the candidate worktree: the
artifact is bound by hashing its Git tree manifest read-only. Every state
transition is an append-only FIES event carrying the signed statement, so an
auditor can re-verify it offline with their own public key.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import time
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .intelligence.store import FIESStore
from .runtime_guardrails import validate_external_review

SCHEMA = "frozen-review/1"
NS_REVIEW = "outer-loop-frozen-review@v1"
NS_OWNER = "outer-loop-owner-authorization@v1"
EV_CANDIDATE = "frozen_review.candidate_registered"
EV_REVIEW = "frozen_review.review_recorded"
EV_OWNER = "frozen_review.owner_decision_recorded"
SCOPE_PROMOTION = "protected_promotion"
GATE_ENV = "OUTER_LOOP_FROZEN_REVIEW_GATE"
EVENT_SCAN_LIMIT = 10000
MAX_TEXT = 256 * 1024
MAX_SIGNATURE = 16 * 1024
MAX_AGE = timedelta(days=7)
SKEW = timedelta(minutes=5)
CLAIM_TTL_SECONDS = 120
_HEX40 = re.compile(r"[0-9a-f]{40}")
_FP = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")
_SSH_KEYGEN = "/usr/bin/ssh-keygen"
_TABLES = {"reviews", "owner_decisions"}


class FrozenReviewError(Exception):
    """Fail-closed rejection with a stable machine-readable code."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


# ---------------------------------------------------------------- utilities
def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def norm_identity(value: Any) -> str:
    """Case/Unicode/whitespace-insensitive identity form for separation checks."""
    text = unicodedata.normalize("NFKC", str(value))
    text = "".join(c for c in text if unicodedata.category(c) not in ("Cf", "Cc", "Zs", "Zl", "Zp"))
    return text.casefold()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_ts(value: Any) -> datetime:
    if not isinstance(value, str):
        raise FrozenReviewError("BAD_TIMESTAMP", "timestamp must be a string")
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise FrozenReviewError("BAD_TIMESTAMP", "unparseable timestamp") from exc
    if ts.tzinfo is None:
        raise FrozenReviewError("BAD_TIMESTAMP", "timestamp must carry a timezone")
    return ts.astimezone(timezone.utc)


def _layout(base_dir: str | Path) -> dict[str, Path]:
    base = Path(base_dir).expanduser().resolve()
    return {"base": base, "trust": base / "trust", "state": base / "frozen-review",
            "evidence": base / "review-evidence"}


# ----------------------------------------------------------- trust registry
_ROLE_FILES = {"reviewer": "reviewer_signers", "owner": "owner_signers"}


def _parse_signers(path: Path) -> list[dict[str, str]]:
    entries = []
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        idx = next((i for i, p in enumerate(parts) if re.match(r"^(ssh-|ecdsa-|sk-)", p)), None)
        if idx is None or idx + 1 >= len(parts) or idx == 0:
            raise FrozenReviewError("TRUST_REGISTRY_INVALID", f"unparseable line in {path.name}")
        try:
            blob = base64.b64decode(parts[idx + 1], validate=True)
        except Exception as exc:
            raise FrozenReviewError("TRUST_REGISTRY_INVALID", f"bad key blob in {path.name}") from exc
        fp = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
        entries.append({"principal": parts[0].strip('"'), "fingerprint": fp})
    return entries


def _parse_revoked(path: Path) -> dict[str, datetime | None]:
    revoked: dict[str, datetime | None] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if not _FP.fullmatch(parts[0]) or len(parts) > 2:
            raise FrozenReviewError("TRUST_REGISTRY_INVALID", "bad revoked_fingerprints line")
        revoked[parts[0]] = _parse_ts(parts[1]) if len(parts) == 2 else None
    return revoked


def _registry_hash(lay: dict[str, Path]) -> str:
    h = hashlib.sha256()
    for name in ("reviewer_signers", "owner_signers", "revoked_fingerprints"):
        p = lay["trust"] / name
        h.update(name.encode() + b"\0" + (p.read_bytes() if p.is_file() else b"<absent>") + b"\0")
    return h.hexdigest()


def _load_trust(base_dir, kind: str):
    lay = _layout(base_dir)
    path = lay["trust"] / _ROLE_FILES[kind]
    revoked_path = lay["trust"] / "revoked_fingerprints"
    if not path.is_file():
        raise FrozenReviewError("TRUST_REGISTRY_MISSING", f"{_ROLE_FILES[kind]} is not provisioned")
    if not revoked_path.is_file():
        raise FrozenReviewError("TRUST_REGISTRY_MISSING", "revoked_fingerprints is not provisioned")
    entries = _parse_signers(path)
    if not entries:
        raise FrozenReviewError("TRUST_REGISTRY_EMPTY", f"{_ROLE_FILES[kind]} has no signers")
    other = lay["trust"] / _ROLE_FILES["owner" if kind == "reviewer" else "reviewer"]
    if other.is_file():
        other_entries = _parse_signers(other)
        if {e["fingerprint"] for e in entries} & {e["fingerprint"] for e in other_entries}:
            raise FrozenReviewError("KEY_ROLE_OVERLAP", "one key may not hold reviewer and owner roles")
        if {norm_identity(e["principal"]) for e in entries} & {norm_identity(e["principal"]) for e in other_entries}:
            raise FrozenReviewError("PRINCIPAL_ROLE_OVERLAP", "one principal may not hold reviewer and owner roles")
    return path, _parse_revoked(revoked_path), _registry_hash(lay)


def _verify_signature(base_dir, kind: str, message: bytes, signature: str, *, at: datetime | None = None):
    """Return (principal, key_fingerprint, registry_sha256) or raise. Fail closed."""
    if not isinstance(signature, str) or not signature.startswith("-----BEGIN SSH SIGNATURE-----") \
            or len(signature) > MAX_SIGNATURE:
        raise FrozenReviewError("INVALID_SIGNATURE", "not an SSH signature")
    signers, revoked, reg_hash = _load_trust(base_dir, kind)
    namespace = NS_REVIEW if kind == "reviewer" else NS_OWNER
    with tempfile.TemporaryDirectory(prefix="frsig-") as td:
        sigfile = Path(td) / "statement.sig"
        sigfile.write_text(signature)
        try:
            when = ["-O", "verify-time=" + at.strftime("%Y%m%d%H%M%SZ")] if at is not None else []
            found = subprocess.run([_SSH_KEYGEN, "-Y", "find-principals", "-f", str(signers), "-s", str(sigfile),
                                    *when], capture_output=True, timeout=20)
            principals = [p for p in found.stdout.decode(errors="replace").splitlines() if p.strip()]
            if found.returncode != 0 or len(principals) != 1:
                raise FrozenReviewError("UNKNOWN_SIGNER", f"signature key is not a registered {kind}")
            cmd = [_SSH_KEYGEN, "-Y", "verify", "-f", str(signers), "-I", principals[0],
                   "-n", namespace, "-s", str(sigfile)]
            cmd += when
            res = subprocess.run(cmd, input=message, capture_output=True, timeout=20)
        except subprocess.TimeoutExpired as exc:
            raise FrozenReviewError("VERIFIER_TIMEOUT", "signature verification timed out") from exc
        except FileNotFoundError as exc:
            raise FrozenReviewError("VERIFIER_UNAVAILABLE", "ssh-keygen not available") from exc
    if res.returncode != 0:
        raise FrozenReviewError("INVALID_SIGNATURE", "signature invalid, expired, wrong namespace or not authorized")
    match = _FP.search(res.stdout.decode(errors="replace"))
    if not match:
        raise FrozenReviewError("INVALID_SIGNATURE", "verifier did not report a key fingerprint")
    fp = match.group(0)
    if fp in revoked:
        ts = revoked[fp]
        if ts is None or at is None or at >= ts:
            raise FrozenReviewError("REVOKED_KEY", "signing key has been revoked")
    return principals[0], fp, reg_hash


# ------------------------------------------------------------------ git/hash
def _git(repo: Path, *args: str) -> bytes:
    env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1",
           "HOME": "/nonexistent", "GIT_OPTIONAL_LOCKS": "0"}
    try:
        res = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
                             capture_output=True, env=env, timeout=60)
    except subprocess.TimeoutExpired as exc:
        raise FrozenReviewError("GIT_TIMEOUT", "git timed out") from exc
    if res.returncode != 0:
        raise FrozenReviewError("GIT_ERROR", "git could not resolve the frozen commit")
    return res.stdout


def _compute_artifact(repo: Path, commit: str) -> tuple[str, str, bytes]:
    """Read-only: (tree_oid, sha256 of the tree manifest, manifest bytes). No checkout."""
    if not isinstance(commit, str) or not _HEX40.fullmatch(commit):
        raise FrozenReviewError("BAD_COMMIT", "commit must be a full lowercase 40-hex SHA")
    _git(repo, "cat-file", "-e", f"{commit}^{{commit}}")
    tree = _git(repo, "rev-parse", f"{commit}^{{tree}}").decode().strip()
    manifest = _git(repo, "ls-tree", "-r", "-z", "--full-tree", commit)
    return tree, sha256_hex(manifest), manifest


def _guard_repo(base_dir, repo_path, allowed_roots: Iterable[str | Path] | None) -> Path:
    repo = Path(repo_path).expanduser().resolve()
    roots = [_layout(base_dir)["base"]] + [Path(r).expanduser().resolve() for r in (allowed_roots or [])]
    if not any(repo == r or r in repo.parents for r in roots):
        raise FrozenReviewError("PATH_OUTSIDE_ROOTS", "repository is outside the allowed roots")
    if not (repo / ".git").exists():
        raise FrozenReviewError("NOT_A_REPO", "no Git repository at the given path")
    return repo


def _normalize_criteria(criteria: Any) -> list[dict[str, Any]]:
    if not isinstance(criteria, list) or not criteria:
        raise FrozenReviewError("BAD_CRITERIA", "criteria must be a non-empty list")
    out, seen = [], set()
    for c in criteria:
        if not isinstance(c, dict) or not isinstance(c.get("id"), str) or not c["id"].strip() \
                or not isinstance(c.get("statement"), str) or not c["statement"].strip():
            raise FrozenReviewError("BAD_CRITERIA", "each criterion needs a non-empty id and statement")
        if c["id"] in seen:
            raise FrozenReviewError("BAD_CRITERIA", "duplicate criterion id")
        seen.add(c["id"])
        out.append(dict(c))
    return sorted(out, key=lambda c: c["id"])


# ---------------------------------------------------------------- local index
def _db(base_dir) -> sqlite3.Connection:
    state = _layout(base_dir)["state"]
    state.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(state / "frozen_review.sqlite3", timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS requests(
      request_id TEXT PRIMARY KEY, body_json TEXT NOT NULL, repo_path TEXT NOT NULL,
      registered_at TEXT NOT NULL, fies_event_id TEXT);
    CREATE TABLE IF NOT EXISTS reviews(
      request_id TEXT PRIMARY KEY REFERENCES requests(request_id),
      statement_sha256 TEXT NOT NULL UNIQUE,
      state TEXT NOT NULL CHECK(state IN ('reserved','recorded')),
      claim_token TEXT, claimed_at REAL, fies_event_id TEXT, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS owner_decisions(
      request_id TEXT PRIMARY KEY REFERENCES requests(request_id),
      statement_sha256 TEXT NOT NULL UNIQUE,
      state TEXT NOT NULL CHECK(state IN ('reserved','recorded')),
      claim_token TEXT, claimed_at REAL, fies_event_id TEXT, created_at TEXT NOT NULL);
    CREATE TRIGGER IF NOT EXISTS requests_no_delete BEFORE DELETE ON requests
      BEGIN SELECT RAISE(ABORT,'append-only'); END;
    CREATE TRIGGER IF NOT EXISTS requests_no_rewrite BEFORE UPDATE ON requests
      WHEN OLD.fies_event_id IS NOT NULL BEGIN SELECT RAISE(ABORT,'append-only'); END;
    CREATE TRIGGER IF NOT EXISTS reviews_no_delete BEFORE DELETE ON reviews
      BEGIN SELECT RAISE(ABORT,'append-only'); END;
    CREATE TRIGGER IF NOT EXISTS reviews_no_rewrite BEFORE UPDATE ON reviews
      WHEN OLD.state='recorded' BEGIN SELECT RAISE(ABORT,'append-only'); END;
    CREATE TRIGGER IF NOT EXISTS owner_no_delete BEFORE DELETE ON owner_decisions
      BEGIN SELECT RAISE(ABORT,'append-only'); END;
    CREATE TRIGGER IF NOT EXISTS owner_no_rewrite BEFORE UPDATE ON owner_decisions
      WHEN OLD.state='recorded' BEGIN SELECT RAISE(ABORT,'append-only'); END;
    """)
    return conn


def _load_request(base_dir, request_id: Any) -> dict[str, Any]:
    if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{64}", request_id):
        raise FrozenReviewError("UNKNOWN_REQUEST", "request_id missing or malformed")
    if not (_layout(base_dir)["state"] / "frozen_review.sqlite3").is_file():
        raise FrozenReviewError("UNKNOWN_REQUEST", "no such frozen review request")
    conn = _db(base_dir)
    try:
        row = conn.execute("SELECT * FROM requests WHERE request_id=?", (request_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise FrozenReviewError("UNKNOWN_REQUEST", "no such frozen review request")
    return {"body": json.loads(row["body_json"]), "repo_path": row["repo_path"],
            "registered_at": row["registered_at"], "fies_event_id": row["fies_event_id"]}


def _reserve(base_dir, table: str, request_id: str, stmt_sha: str, dup_code: str) -> str:
    """Atomically claim the single terminal slot for this request. Returns claim token."""
    assert table in _TABLES
    token, now = uuid.uuid4().hex, time.time()
    conn = _db(base_dir)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(f"SELECT * FROM {table} WHERE request_id=?", (request_id,)).fetchone()
        try:
            if row is None:
                conn.execute(f"INSERT INTO {table}(request_id,statement_sha256,state,claim_token,claimed_at,created_at)"
                             " VALUES(?,?,?,?,?,?)",
                             (request_id, stmt_sha, "reserved", token, now, _utcnow().isoformat()))
            elif row["state"] == "reserved" and row["statement_sha256"] == stmt_sha:
                if (row["claimed_at"] or 0) >= now - CLAIM_TTL_SECONDS:
                    conn.execute("ROLLBACK")
                    raise FrozenReviewError("SUBMISSION_IN_PROGRESS", "an identical submission is being recorded")
                # Earlier attempt released its claim or crashed: resume idempotently.
                conn.execute(f"UPDATE {table} SET claim_token=?, claimed_at=? WHERE request_id=?",
                             (token, now, request_id))
            else:
                conn.execute("ROLLBACK")
                raise FrozenReviewError(dup_code, "a terminal record already exists for this request")
            conn.execute("COMMIT")
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK")
            raise FrozenReviewError(dup_code, "duplicate statement") from exc
    finally:
        conn.close()
    return token


def _release(base_dir, table: str, request_id: str, token: str) -> None:
    assert table in _TABLES
    conn = _db(base_dir)
    try:
        conn.execute(f"UPDATE {table} SET claimed_at=0 WHERE request_id=? AND state='reserved' AND claim_token=?",
                     (request_id, token))
    finally:
        conn.close()


def _finalize(base_dir, table: str, request_id: str, token: str, event_id: str) -> None:
    assert table in _TABLES
    conn = _db(base_dir)
    try:
        conn.execute(f"UPDATE {table} SET state='recorded', fies_event_id=? WHERE request_id=? "
                     "AND state='reserved' AND claim_token=?", (event_id, request_id, token))
    finally:
        conn.close()


def _write_evidence(base_dir, doc: dict[str, Any]) -> str:
    """Content-addressed, read-only evidence outside any candidate worktree. Public data only."""
    data = canonical(doc).encode()
    digest = sha256_hex(data)
    directory = _layout(base_dir)["evidence"]
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / f"{digest}.json"
    if final.exists():
        if final.read_bytes() != data:
            raise FrozenReviewError("EVIDENCE_CONFLICT", "evidence path exists with different content")
        return digest
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        os.write(fd, data)
        os.fchmod(fd, 0o444)
    finally:
        os.close(fd)
    os.replace(tmp, final)
    return digest


def _scan(store: FIESStore, event_type: str) -> list[dict[str, Any]]:
    """All events of one type. Fails closed if the scan window could hide evidence."""
    rows = store.list_events(event_type=event_type, limit=EVENT_SCAN_LIMIT)
    if len(rows) >= EVENT_SCAN_LIMIT:
        raise FrozenReviewError("EVENT_SCAN_LIMIT", f"{event_type} events may exceed the scan window")
    return rows


def _events_for(store: FIESStore, event_type: str, request_id: str) -> list[dict[str, Any]]:
    rows = [e for e in _scan(store, event_type)
            if isinstance(e.get("payload"), dict) and e["payload"].get("request_id") == request_id]
    return sorted(rows, key=lambda e: (e["occurred_at"], e["event_id"]))


def _find_by_statement(store: FIESStore, event_type: str, stmt_sha: str) -> dict[str, Any] | None:
    for e in _scan(store, event_type):
        if isinstance(e.get("payload"), dict) and e["payload"].get("statement_sha256") == stmt_sha:
            return e
    return None


# ------------------------------------------------------------- statements
def _parse_statement(text: Any, expected_type: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text or len(text.encode()) > MAX_TEXT:
        raise FrozenReviewError("BAD_STATEMENT", "statement missing or too large")
    try:
        obj = json.loads(text)
    except ValueError as exc:
        raise FrozenReviewError("BAD_STATEMENT", "statement is not JSON") from exc
    if not isinstance(obj, dict) or canonical(obj) != text:
        raise FrozenReviewError("NON_CANONICAL_STATEMENT", "statement must be canonical JSON")
    if obj.get("schema") != SCHEMA or obj.get("type") != expected_type:
        raise FrozenReviewError("BAD_STATEMENT", "wrong schema or statement type")
    if not isinstance(obj.get("nonce"), str) or len(obj["nonce"]) < 16:
        raise FrozenReviewError("BAD_STATEMENT", "nonce of at least 16 characters required")
    if expected_type == "owner_authorization" and obj.get("scope") != SCOPE_PROMOTION:
        raise FrozenReviewError("BAD_SCOPE", f"owner statement scope must be {SCOPE_PROMOTION}")
    return obj


def _check_times(obj: dict[str, Any], now: datetime) -> None:
    issued = _parse_ts(obj.get("issued_at"))
    if issued > now + SKEW:
        raise FrozenReviewError("FUTURE_STATEMENT", "statement is issued in the future")
    if now - issued > MAX_AGE:
        raise FrozenReviewError("STALE_STATEMENT", "statement is older than the allowed window")
    if obj.get("expires_at") is not None and _parse_ts(obj["expires_at"]) < now:
        raise FrozenReviewError("EXPIRED_STATEMENT", "statement has expired")


def _check_bindings(obj: dict[str, Any], body: dict[str, Any]) -> None:
    for key, code in (("project_id", "PROJECT_MISMATCH"), ("artifact_commit_sha", "STALE_COMMIT"),
                      ("artifact_sha256", "STALE_ARTIFACT_HASH"), ("criteria_sha256", "CRITERIA_MISMATCH")):
        if obj.get(key) != body[key]:
            raise FrozenReviewError(code, f"{key} does not match the frozen request")


def _check_separation(body: dict[str, Any], principal: str, fp: str, session_id: Any) -> None:
    who = norm_identity(principal)
    if who in {norm_identity(body["builder_client_id"]), norm_identity(body["registered_by"])}:
        raise FrozenReviewError("SELF_REVIEW", "signer is the builder or the registering principal")
    if who in {norm_identity(c) for c in body["contributor_client_ids"]}:
        raise FrozenReviewError("CONTRIBUTOR_REVIEW", "signer is a recorded contributor")
    if fp in set(body.get("builder_key_fingerprints", [])):
        raise FrozenReviewError("SELF_REVIEW", "signing key belongs to the builder")
    if isinstance(session_id, str) and norm_identity(session_id) == norm_identity(body["builder_session_id"]):
        raise FrozenReviewError("SESSION_REUSE", "reviewer session equals builder session")


# ------------------------------------------------------------------ public API
def register_request(base_dir, *, project_id: str, run_id: str, repo_path: str, commit_sha: str,
                     criteria: list[dict[str, Any]], builder_client_id: str, builder_session_id: str,
                     registered_by: str, contributor_client_ids: Iterable[str] = (),
                     builder_key_fingerprints: Iterable[str] = (), prior_evidence_refs: Iterable[str] = (),
                     allowed_roots: Iterable[str | Path] | None = None,
                     now: datetime | None = None) -> dict[str, Any]:
    """Freeze an existing commit for independent review. Hashes it read-only; no rebuild."""
    for name, val in (("project_id", project_id), ("run_id", run_id), ("builder_client_id", builder_client_id),
                      ("builder_session_id", builder_session_id), ("registered_by", registered_by)):
        if not isinstance(val, str) or not val.strip():
            raise FrozenReviewError("BAD_REQUEST", f"{name} required")
    repo = _guard_repo(base_dir, repo_path, allowed_roots)
    tree_oid, artifact_sha, _ = _compute_artifact(repo, commit_sha)
    crit = _normalize_criteria(criteria)
    criteria_sha = sha256_hex(canonical(crit))
    request_id = sha256_hex(canonical({"project_id": project_id, "run_id": run_id,
                                       "artifact_commit_sha": commit_sha, "artifact_sha256": artifact_sha,
                                       "criteria_sha256": criteria_sha}))
    body = {"schema": SCHEMA, "request_id": request_id, "project_id": project_id, "run_id": run_id,
            "artifact_commit_sha": commit_sha, "tree_oid": tree_oid, "artifact_sha256": artifact_sha,
            "criteria_sha256": criteria_sha, "criteria": crit, "criteria_ids": [c["id"] for c in crit],
            "builder_client_id": builder_client_id, "builder_session_id": builder_session_id,
            "registered_by": registered_by, "contributor_client_ids": sorted(set(contributor_client_ids)),
            "builder_key_fingerprints": sorted(set(builder_key_fingerprints)),
            "prior_evidence_refs": sorted(set(prior_evidence_refs)), "status": "candidate_local"}
    registered_at = (now or _utcnow()).isoformat()
    conn = _db(base_dir)
    try:
        try:
            conn.execute("INSERT INTO requests(request_id,body_json,repo_path,registered_at) VALUES(?,?,?,?)",
                         (request_id, canonical(body), str(repo), registered_at))
        except sqlite3.IntegrityError:
            row = conn.execute("SELECT fies_event_id, registered_at FROM requests WHERE request_id=?",
                               (request_id,)).fetchone()
            if row["fies_event_id"]:
                raise FrozenReviewError("DUPLICATE_REQUEST", f"already registered as {request_id}") from None
            if (now or _utcnow()) - _parse_ts(row["registered_at"]) < timedelta(seconds=CLAIM_TTL_SECONDS):
                raise FrozenReviewError("SUBMISSION_IN_PROGRESS", "registration is being recorded") from None
        event = FIESStore(base_dir).record_event(
            EV_CANDIDATE, {**body, "registered_at": registered_at}, project_id=project_id, run_id=run_id,
            artifact_id=commit_sha)
        conn.execute("UPDATE requests SET fies_event_id=? WHERE request_id=? AND fies_event_id IS NULL",
                     (event["event_id"], request_id))
    finally:
        conn.close()
    return {"request_id": request_id, "state": "candidate_local", "fies_event_id": event["event_id"],
            "artifact_commit_sha": commit_sha, "artifact_sha256": artifact_sha, "criteria_sha256": criteria_sha}


def build_review_packet(base_dir, request_id: str, *, allowed_roots=None) -> dict[str, Any]:
    """What the human reviewer inspects. Contains no secrets and cannot sign anything."""
    req = _load_request(base_dir, request_id)
    repo = _guard_repo(base_dir, req["repo_path"], allowed_roots)
    _, art, manifest = _compute_artifact(repo, req["body"]["artifact_commit_sha"])
    if art != req["body"]["artifact_sha256"]:
        raise FrozenReviewError("ARTIFACT_DRIFT", "live tree manifest no longer matches the frozen hash")
    return {"request": req["body"],
            "tree_manifest": [e.decode(errors="replace") for e in manifest.split(b"\0") if e],
            "review_namespace": NS_REVIEW, "owner_namespace": NS_OWNER,
            "independent_check": "git ls-tree -r -z --full-tree <commit> | sha256sum must equal artifact_sha256"}


def submit_review(base_dir, statement: str, signature: str, *, now: datetime | None = None,
                  allowed_roots=None) -> dict[str, Any]:
    """Record a human-signed review of the frozen artifact. Identity comes from the signature only."""
    now = now or _utcnow()
    obj = _parse_statement(statement, "review")
    req = _load_request(base_dir, obj.get("request_id"))
    body = req["body"]
    _check_times(obj, now)
    _check_bindings(obj, body)
    repo = _guard_repo(base_dir, req["repo_path"], allowed_roots)
    try:
        _, live, _ = _compute_artifact(repo, body["artifact_commit_sha"])
    except FrozenReviewError as exc:
        raise FrozenReviewError("ARTIFACT_DRIFT", "frozen commit can no longer be read") from exc
    if live != body["artifact_sha256"]:
        raise FrozenReviewError("ARTIFACT_DRIFT", "live tree manifest differs from the frozen hash")
    principal, fp, reg_hash = _verify_signature(base_dir, "reviewer", statement.encode(), signature)
    if obj.get("reviewer_principal") != principal:
        raise FrozenReviewError("PRINCIPAL_MISMATCH", "claimed principal differs from the signature's principal")
    _check_separation(body, principal, fp, obj.get("reviewer_session_id"))
    stmt_sha = sha256_hex(statement)
    findings = obj.get("findings")
    errors = validate_external_review(
        {"artifact_commit_sha": body["artifact_commit_sha"], "reviewer_actor": principal,
         "reviewer_session_id": obj.get("reviewer_session_id"), "review_evidence_ref": "statement:" + stmt_sha,
         "findings": findings},
        expected_commit=body["artifact_commit_sha"], criteria=[{"id": i} for i in body["criteria_ids"]],
        builder_actor=body["builder_client_id"])
    if errors:
        raise FrozenReviewError("INVALID_FINDINGS", "; ".join(errors))
    verdict = "pass" if all(f["pass"] for f in findings) else "fail"
    if obj.get("verdict") != verdict:
        raise FrozenReviewError("VERDICT_MISMATCH", "verdict must be pass iff every finding passes")
    token = _reserve(base_dir, "reviews", body["request_id"], stmt_sha, "DUPLICATE_REVIEW")
    store = FIESStore(base_dir)
    try:
        existing = _find_by_statement(store, EV_REVIEW, stmt_sha)
        if existing:
            _finalize(base_dir, "reviews", body["request_id"], token, existing["event_id"])
            raise FrozenReviewError("DUPLICATE_REVIEW", f"already recorded as event {existing['event_id']}")
        evidence_sha = _write_evidence(base_dir, {"kind": "review", "statement": statement, "signature": signature,
                                                   "signer_fingerprint": fp, "signer_principal": principal})
        event = store.record_event(
            EV_REVIEW,
            {"request_id": body["request_id"], "project_id": body["project_id"],
             "commit_sha": body["artifact_commit_sha"], "artifact_sha256": body["artifact_sha256"],
             "criteria_sha256": body["criteria_sha256"], "verdict": verdict,
             "status": f"independently_reviewed_{verdict}", "reviewer_principal": principal,
             "reviewer_key_fingerprint": fp, "statement_sha256": stmt_sha, "evidence_sha256": evidence_sha,
             "trust_registry_sha256": reg_hash, "statement": statement, "signature": signature},
            project_id=body["project_id"], run_id=body["run_id"], artifact_id=body["artifact_commit_sha"])
    except FrozenReviewError as exc:
        if exc.code != "DUPLICATE_REVIEW":  # a duplicate was already finalized above
            _release(base_dir, "reviews", body["request_id"], token)
        raise
    except Exception:
        _release(base_dir, "reviews", body["request_id"], token)
        raise
    _finalize(base_dir, "reviews", body["request_id"], token, event["event_id"])
    return {"request_id": body["request_id"], "state": f"independently_reviewed_{verdict}",
            "verdict": verdict, "fies_event_id": event["event_id"], "evidence_sha256": evidence_sha,
            "reviewer_key_fingerprint": fp}


def submit_owner_decision(base_dir, statement: str, signature: str, *, now: datetime | None = None,
                          allowed_roots=None) -> dict[str, Any]:
    """Record the owner's separately authenticated decision on an independently reviewed candidate."""
    now = now or _utcnow()
    obj = _parse_statement(statement, "owner_authorization")
    req = _load_request(base_dir, obj.get("request_id"))
    body = req["body"]
    _check_times(obj, now)
    _check_bindings(obj, body)
    if obj.get("decision") not in ("authorize", "reject"):
        raise FrozenReviewError("BAD_STATEMENT", "decision must be authorize or reject")
    principal, fp, reg_hash = _verify_signature(base_dir, "owner", statement.encode(), signature)
    if obj.get("owner_principal") != principal:
        raise FrozenReviewError("PRINCIPAL_MISMATCH", "claimed owner differs from the signature's principal")
    _check_separation(body, principal, fp, None)
    state = derive_state(base_dir, body["request_id"])
    review = state.get("review")
    if not review:
        raise FrozenReviewError("NO_REVIEW", "no independently verified review exists for this request")
    if obj.get("review_statement_sha256") != review["statement_sha256"]:
        raise FrozenReviewError("REVIEW_MISMATCH", "decision does not reference the recorded review")
    if fp == review["reviewer_key_fingerprint"]:
        raise FrozenReviewError("OWNER_REVIEWER_KEY_REUSE", "owner and reviewer must use different keys")
    if obj["decision"] == "authorize" and review["verdict"] != "pass":
        raise FrozenReviewError("REVIEW_NOT_PASSING", "cannot authorize a failed review")
    stmt_sha = sha256_hex(statement)
    token = _reserve(base_dir, "owner_decisions", body["request_id"], stmt_sha, "DUPLICATE_OWNER_DECISION")
    store = FIESStore(base_dir)
    try:
        existing = _find_by_statement(store, EV_OWNER, stmt_sha)
        if existing:
            _finalize(base_dir, "owner_decisions", body["request_id"], token, existing["event_id"])
            raise FrozenReviewError("DUPLICATE_OWNER_DECISION", f"already recorded as event {existing['event_id']}")
        evidence_sha = _write_evidence(base_dir, {"kind": "owner_decision", "statement": statement,
                                                   "signature": signature, "signer_fingerprint": fp,
                                                   "signer_principal": principal})
        label = "owner_authorized" if obj["decision"] == "authorize" else "owner_rejected"
        event = store.record_event(
            EV_OWNER,
            {"request_id": body["request_id"], "project_id": body["project_id"],
             "commit_sha": body["artifact_commit_sha"], "artifact_sha256": body["artifact_sha256"],
             "criteria_sha256": body["criteria_sha256"], "verdict": obj["decision"], "status": label,
             "owner_principal": principal, "owner_key_fingerprint": fp,
             "review_statement_sha256": review["statement_sha256"], "statement_sha256": stmt_sha,
             "evidence_sha256": evidence_sha, "trust_registry_sha256": reg_hash,
             "statement": statement, "signature": signature},
            project_id=body["project_id"], run_id=body["run_id"], artifact_id=body["artifact_commit_sha"])
    except FrozenReviewError as exc:
        if exc.code != "DUPLICATE_OWNER_DECISION":  # a duplicate was already finalized above
            _release(base_dir, "owner_decisions", body["request_id"], token)
        raise
    except Exception:
        _release(base_dir, "owner_decisions", body["request_id"], token)
        raise
    _finalize(base_dir, "owner_decisions", body["request_id"], token, event["event_id"])
    return {"request_id": body["request_id"], "state": label, "fies_event_id": event["event_id"],
            "evidence_sha256": evidence_sha, "owner_key_fingerprint": fp}


def _evidence_intact(base_dir, payload: dict[str, Any]) -> bool:
    p = _layout(base_dir)["evidence"] / f"{payload.get('evidence_sha256', '')}.json"
    return p.is_file() and sha256_hex(p.read_bytes()) == payload.get("evidence_sha256")


def _validate_recorded(base_dir, kind: str, event: dict[str, Any], cand: dict[str, Any]) -> dict[str, Any]:
    """Re-verify a recorded event from scratch. Never trust the event type alone."""
    p = event["payload"]
    stmt = p.get("statement")
    expected = "review" if kind == "reviewer" else "owner_authorization"
    obj = _parse_statement(stmt, expected)
    if sha256_hex(stmt) != p.get("statement_sha256"):
        raise FrozenReviewError("EVENT_HASH_MISMATCH", "statement hash differs from event")
    _check_bindings(obj, cand)
    issued = _parse_ts(obj.get("issued_at"))
    principal, fp, _ = _verify_signature(base_dir, kind, stmt.encode(), p.get("signature"), at=issued)
    key = "reviewer_principal" if kind == "reviewer" else "owner_principal"
    fpkey = "reviewer_key_fingerprint" if kind == "reviewer" else "owner_key_fingerprint"
    if obj.get(key) != principal or p.get(key) != principal or p.get(fpkey) != fp:
        raise FrozenReviewError("PRINCIPAL_MISMATCH", "event identity differs from verified signature")
    _check_separation(cand, principal, fp, obj.get("reviewer_session_id"))
    if not _evidence_intact(base_dir, p):
        raise FrozenReviewError("EVIDENCE_TAMPERED", "evidence file missing or altered")
    return obj


def derive_state(base_dir, request_id: str) -> dict[str, Any]:
    """State is derived only from re-verified append-only FIES events, never from a mutable column."""
    store = FIESStore(base_dir)
    cands = _events_for(store, EV_CANDIDATE, request_id)
    if not cands:
        return {"request_id": request_id, "state": "unknown", "review": None, "owner_decision": None,
                "anomalies": []}
    cand = cands[0]["payload"]
    anomalies: list[dict[str, str]] = [{"event_id": e["event_id"], "code": "DUPLICATE_CANDIDATE_EVENT"}
                                       for e in cands[1:]]
    review = owner = None
    for e in _events_for(store, EV_REVIEW, request_id):
        try:
            obj = _validate_recorded(base_dir, "reviewer", e, cand)
        except FrozenReviewError as exc:
            anomalies.append({"event_id": e["event_id"], "code": exc.code})
            continue
        if review is not None:
            anomalies.append({"event_id": e["event_id"], "code": "EXTRA_REVIEW_EVENT"})
            continue
        p = e["payload"]
        review = {"event_id": e["event_id"], "verdict": obj["verdict"], "principal": p["reviewer_principal"],
                  "reviewer_key_fingerprint": p["reviewer_key_fingerprint"], "statement_sha256": p["statement_sha256"]}
    if review:
        for e in _events_for(store, EV_OWNER, request_id):
            try:
                obj = _validate_recorded(base_dir, "owner", e, cand)
                if obj.get("review_statement_sha256") != review["statement_sha256"]:
                    raise FrozenReviewError("REVIEW_MISMATCH", "decision references a different review")
                if obj["decision"] == "authorize" and review["verdict"] != "pass":
                    raise FrozenReviewError("REVIEW_NOT_PASSING", "authorization of a failed review")
                if e["payload"]["owner_key_fingerprint"] == review["reviewer_key_fingerprint"]:
                    raise FrozenReviewError("OWNER_REVIEWER_KEY_REUSE", "same key")
            except FrozenReviewError as exc:
                anomalies.append({"event_id": e["event_id"], "code": exc.code})
                continue
            if owner is not None:
                anomalies.append({"event_id": e["event_id"], "code": "EXTRA_OWNER_EVENT"})
                continue
            owner = {"event_id": e["event_id"], "decision": obj["decision"],
                     "principal": e["payload"]["owner_principal"],
                     "owner_key_fingerprint": e["payload"]["owner_key_fingerprint"]}
    if owner:
        state = "owner_authorized" if owner["decision"] == "authorize" else "owner_rejected"
    elif review:
        state = f"independently_reviewed_{review['verdict']}"
    else:
        state = "candidate_local"
    return {"request_id": request_id, "state": state, "trust_registry_sha256": _registry_hash(_layout(base_dir)),
            "artifact_commit_sha": cand["artifact_commit_sha"],
            "artifact_sha256": cand["artifact_sha256"], "criteria_sha256": cand["criteria_sha256"],
            "review": review, "owner_decision": owner, "anomalies": anomalies}


def assert_promotable(base_dir, request_id: str, *, artifact_commit_sha: str, artifact_sha256: str) -> dict[str, Any]:
    """Gate predicate for a FUTURE protected-promotion integration (not wired in this PR)."""
    st = derive_state(base_dir, request_id)
    if st["state"] != "owner_authorized":
        raise FrozenReviewError("NOT_PROMOTABLE", f"state is {st['state']}, owner_authorized required")
    if st["artifact_commit_sha"] != artifact_commit_sha or st["artifact_sha256"] != artifact_sha256:
        raise FrozenReviewError("NOT_PROMOTABLE", "artifact does not match the authorized hashes")
    return st


def export_evidence_bundle(base_dir, request_id: str) -> dict[str, Any]:
    """Public, secret-free bundle for offline verification with the owner's own public keys."""
    store = FIESStore(base_dir)
    events = []
    for et in (EV_CANDIDATE, EV_REVIEW, EV_OWNER):
        for e in _events_for(store, et, request_id):
            events.append({k: e[k] for k in ("event_id", "event_type", "occurred_at", "payload", "payload_sha256")})
    return {"schema": SCHEMA, "request_id": request_id, "events": events,
            "trust_registry_sha256": _registry_hash(_layout(base_dir))}


def trust_summary(base_dir) -> dict[str, Any]:
    """Fingerprints in the device registry, for the owner to compare against their own keys."""
    lay = _layout(base_dir)
    out: dict[str, Any] = {"trust_registry_sha256": _registry_hash(lay), "roles": {}}
    for kind, name in _ROLE_FILES.items():
        p = lay["trust"] / name
        out["roles"][kind] = _parse_signers(p) if p.is_file() else None
    rp = lay["trust"] / "revoked_fingerprints"
    out["revoked_provisioned"] = rp.is_file()
    return out


# ------------------------------------------------------------ promotion gate
def gate_mode() -> str:
    """'off' (default; no behaviour change) or 'enforce'. Any other value fails closed."""
    value = os.environ.get(GATE_ENV, "off").strip().lower()
    if value not in ("off", "enforce"):
        raise FrozenReviewError("GATE_MODE_INVALID", f"{GATE_ENV} must be 'off' or 'enforce'")
    return value


def _task_spec_criteria(repo: Path, commit: str) -> dict[str, str]:
    try:
        spec = json.loads(_git(repo, "show", f"{commit}:.outer_loop/task_spec.json"))
        items = spec["acceptance_criteria"]
        return {c["id"]: c["statement"] for c in items}
    except (FrozenReviewError, ValueError, KeyError, TypeError) as exc:
        raise FrozenReviewError("CRITERIA_SOURCE_MISSING",
                                "frozen task_spec acceptance criteria unreadable at the promoted commit") from exc


def enforce_promotion_gate(base_dir, project_id: str, commit_sha: str, *, repo_path) -> dict[str, Any] | None:
    """Additive guard for every code path that merges a candidate into master.

    No-op when OUTER_LOOP_FROZEN_REVIEW_GATE is unset/'off'. When 'enforce', the exact commit
    must have an owner_authorized request whose chain re-verifies, with no anomalies, whose
    frozen artifact hash still equals the live tree hash and whose recorded criteria still
    equal the commit's own frozen task_spec. It only ever adds a refusal; it never relaxes
    rails, sensors, verification or strict-mode checks.
    """
    if gate_mode() == "off":
        return None
    if not isinstance(commit_sha, str) or not _HEX40.fullmatch(commit_sha):
        raise FrozenReviewError("BAD_COMMIT", "promotion commit must be a full lowercase 40-hex SHA")
    repo = Path(repo_path).expanduser().resolve()
    store = FIESStore(base_dir)
    cands = [e for e in _scan(store, EV_CANDIDATE)
             if isinstance(e.get("payload"), dict) and e["payload"].get("project_id") == project_id
             and e["payload"].get("artifact_commit_sha") == commit_sha]
    if not cands:
        raise FrozenReviewError("NO_REVIEW_EVIDENCE", "no frozen review request exists for this exact commit")
    failures: list[str] = []
    for e in sorted(cands, key=lambda x: (x["occurred_at"], x["event_id"]), reverse=True):
        cand = e["payload"]
        try:
            st = derive_state(base_dir, cand["request_id"])
            if st["anomalies"]:
                raise FrozenReviewError("ANOMALIES_PRESENT", "evidence chain has invalid or extra events")
            assert_promotable(base_dir, cand["request_id"], artifact_commit_sha=commit_sha,
                              artifact_sha256=cand["artifact_sha256"])
            _, live, _ = _compute_artifact(repo, commit_sha)
            if live != cand["artifact_sha256"]:
                raise FrozenReviewError("STALE_ARTIFACT_HASH", "live tree differs from the authorized hash")
            if _task_spec_criteria(repo, commit_sha) != {c["id"]: c["statement"] for c in cand["criteria"]}:
                raise FrozenReviewError("CRITERIA_MISMATCH", "frozen task_spec differs from the reviewed criteria")
            return {"request_id": cand["request_id"], "artifact_commit_sha": commit_sha,
                    "artifact_sha256": cand["artifact_sha256"], "criteria_sha256": cand["criteria_sha256"],
                    "review_event_id": st["review"]["event_id"], "owner_event_id": st["owner_decision"]["event_id"]}
        except FrozenReviewError as exc:
            failures.append(f"{cand.get('request_id', '?')[:12]}:{exc.code}")
    raise FrozenReviewError("PROMOTION_BLOCKED", "; ".join(failures))
