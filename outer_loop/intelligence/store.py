"""Durable, low-dependency evidence store for factory learning and dogfooding.

Design properties:
- SQLite WAL for operational metadata; JSONL snapshots for portable datasets.
- Append-only event, assessment, evaluation, and approval records.
- Content hashes and immutable dataset versions.
- No automatic production self-modification. Promotion is an explicit,
  human-authorized state transition after independent gates pass.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional

SCHEMA_VERSION = 1
LEARNING_STATUSES = frozenset({"not_eligible", "candidate_eligible", "escalate", "awaiting_independent_review"})
# Volatile fields excluded from replay-equality digests.
RECEIPT_VOLATILE = frozenset({"created_at", "experiment_budget"})
DECISION_VOLATILE = frozenset({"created_at"})
FINDING_VOLATILE = frozenset({"created_at"})


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class FIESStore:
    """SQLite-backed FIES repository rooted under the factory base directory."""

    def __init__(self, base_dir: str | Path):
        self.base_dir = Path(base_dir).expanduser().resolve()
        self.root = self.base_dir / "intelligence"
        self.datasets_dir = self.root / "datasets"
        self.root.mkdir(parents=True, exist_ok=True)
        self.datasets_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "fies.sqlite3"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _init_db(self) -> None:
        with self._connect() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS metadata (
              key TEXT PRIMARY KEY, value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
              event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL,
              occurred_at TEXT NOT NULL, project_id TEXT, run_id TEXT,
              goal_version TEXT, artifact_id TEXT, payload_json TEXT NOT NULL,
              payload_sha256 TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_events_type_time ON events(event_type, occurred_at);
            CREATE TABLE IF NOT EXISTS dataset_versions (
              dataset_id TEXT NOT NULL, version TEXT NOT NULL,
              purpose TEXT NOT NULL, path TEXT NOT NULL, record_count INTEGER NOT NULL,
              content_sha256 TEXT NOT NULL, manifest_json TEXT NOT NULL,
              created_at TEXT NOT NULL, PRIMARY KEY(dataset_id, version)
            );
            CREATE TABLE IF NOT EXISTS assessments (
              assessment_id TEXT PRIMARY KEY, case_id TEXT NOT NULL,
              artifact_id TEXT, reviewer_id TEXT NOT NULL, expertise TEXT NOT NULL,
              dimension TEXT NOT NULL, decision TEXT NOT NULL,
              confidence REAL, evidence_json TEXT NOT NULL,
              assumptions_json TEXT NOT NULL, objections_json TEXT NOT NULL,
              created_at TEXT NOT NULL, supersedes TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_assessments_case ON assessments(case_id, dimension);
            CREATE TABLE IF NOT EXISTS experiments (
              experiment_id TEXT PRIMARY KEY, name TEXT NOT NULL,
              baseline_ref TEXT NOT NULL, candidate_ref TEXT NOT NULL,
              dataset_id TEXT NOT NULL, dataset_version TEXT NOT NULL,
              metrics_json TEXT NOT NULL, gate_json TEXT NOT NULL,
              status TEXT NOT NULL, created_at TEXT NOT NULL,
              approved_by TEXT, approved_at TEXT
            );
            CREATE TABLE IF NOT EXISTS approvals (
              approval_id TEXT PRIMARY KEY, subject_type TEXT NOT NULL,
              subject_id TEXT NOT NULL, decision TEXT NOT NULL,
              approver TEXT NOT NULL, rationale TEXT NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS milestone_receipts (
              receipt_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
              project_id TEXT NOT NULL, source_kind TEXT NOT NULL,
              source_id TEXT NOT NULL, head_sha TEXT NOT NULL,
              payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
              created_at TEXT NOT NULL, recorded_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_milestone_receipts_source
              ON milestone_receipts(project_id, source_kind, source_id);
            CREATE TABLE IF NOT EXISTS learning_decisions (
              decision_id TEXT PRIMARY KEY, replay_key TEXT NOT NULL UNIQUE,
              receipt_id TEXT NOT NULL, status TEXT NOT NULL,
              reason TEXT NOT NULL, policy_hash TEXT NOT NULL,
              payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
              created_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
              FOREIGN KEY(receipt_id) REFERENCES milestone_receipts(receipt_id)
            );
            CREATE INDEX IF NOT EXISTS idx_learning_decisions_status_time
              ON learning_decisions(status, created_at DESC, decision_id DESC);
            CREATE TABLE IF NOT EXISTS learning_findings (
              finding_id TEXT PRIMARY KEY, receipt_id TEXT NOT NULL,
              reviewer_client_id TEXT NOT NULL, kind TEXT NOT NULL,
              evidence_ref TEXT NOT NULL, payload_json TEXT NOT NULL,
              payload_sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
              recorded_at TEXT NOT NULL,
              FOREIGN KEY(receipt_id) REFERENCES milestone_receipts(receipt_id)
            );
            CREATE INDEX IF NOT EXISTS idx_learning_findings_receipt
              ON learning_findings(receipt_id);
            """)
            c.execute("INSERT OR IGNORE INTO metadata(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))

    def record_event(self, event_type: str, payload: dict[str, Any], *,
                     project_id: str | None = None, run_id: str | None = None,
                     goal_version: str | None = None, artifact_id: str | None = None,
                     occurred_at: str | None = None) -> dict[str, Any]:
        if not event_type.strip():
            raise ValueError("event_type must be non-empty")
        body = canonical_json(payload)
        row = {
            "event_id": str(uuid.uuid4()), "event_type": event_type,
            "occurred_at": occurred_at or utc_now(), "project_id": project_id,
            "run_id": run_id, "goal_version": goal_version,
            "artifact_id": artifact_id, "payload_json": body,
            "payload_sha256": sha256_text(body),
        }
        with self._connect() as c:
            c.execute("""INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)""",
                      tuple(row[k] for k in ("event_id", "event_type", "occurred_at", "project_id", "run_id", "goal_version", "artifact_id", "payload_json", "payload_sha256")))
        event = {**row, "payload": payload}
        # External delivery is never part of the FIES transaction. Append only
        # safe, allowlisted metadata to the separate outbox after commit; any
        # projection failure is deliberately nonblocking.
        try:
            from ..integrations.projections import ALLOWLIST, ProjectionStore
            if event_type in ALLOWLIST:
                outbox = ProjectionStore(self.base_dir)
                outbox.enqueue("gotify", event)
                outbox.enqueue("plane", event)
        except Exception:
            pass
        return event

    def list_events(self, *, event_type: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1 or limit > 10000:
            raise ValueError("limit must be between 1 and 10000")
        query = "SELECT * FROM events"
        args: tuple[Any, ...] = ()
        if event_type:
            query += " WHERE event_type=?"
            args = (event_type,)
        query += " ORDER BY occurred_at DESC LIMIT ?"
        args += (limit,)
        with self._connect() as c:
            rows = c.execute(query, args).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload_json"])} for r in rows]

    def draft_cases_from_events(self, *, limit: int = 500) -> list[dict[str, Any]]:
        """Create *unreviewed candidate cases* from operational events.

        These are drafts, not benchmark labels or ground truth. A curator must
        redact, enrich, deduplicate, and review them before publication.
        """
        events = self.list_events(limit=limit)
        candidates = []
        for event in reversed(events):
            payload = event["payload"]
            candidates.append({
                "case_id": f"event-{event['event_id']}",
                "source": {"type": "factory_execution_event", "event_id": event["event_id"],
                           "event_type": event["event_type"], "payload_sha256": event["payload_sha256"]},
                "domain": payload.get("domain", []) if isinstance(payload, dict) else [],
                "capability": payload.get("capability") if isinstance(payload, dict) else None,
                "inputs": {"event_type": event["event_type"], "payload": payload},
                "expectations": None,
                "review": {"status": "unreviewed_candidate", "reviewers": [], "adjudication": None},
                "tags": ["candidate", "needs-curation"],
            })
        return candidates

    def publish_dataset(self, dataset_id: str, version: str, purpose: str,
                        records: Iterable[dict[str, Any]], *,
                        manifest: dict[str, Any] | None = None) -> dict[str, Any]:
        """Publish an immutable JSONL snapshot. Existing versions are rejected."""
        if not dataset_id or not version or not purpose:
            raise ValueError("dataset_id, version, and purpose are required")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}", dataset_id):
            raise ValueError("dataset_id must be a safe 1-101 character identifier")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,50}", version):
            raise ValueError("version must be a safe 1-51 character identifier")
        rows = list(records)
        if not rows:
            raise ValueError("refusing to publish an empty dataset")
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or not row.get("case_id"):
                raise ValueError(f"record {i} must be an object with case_id")
            if not isinstance(row.get("source"), dict) or not row["source"].get("type"):
                raise ValueError(f"record {i} must declare source.type provenance")
            if not isinstance(row.get("inputs"), dict):
                raise ValueError(f"record {i} must contain an inputs object")
        encoded = "".join(canonical_json(r) + "\n" for r in rows)
        digest = sha256_text(encoded)
        safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in dataset_id)
        safe_version = "".join(ch if ch.isalnum() or ch in ".-_" else "_" for ch in version)
        folder = self.datasets_dir / safe_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{safe_version}.jsonl"
        try:
            with path.open("x", encoding="utf-8") as handle:
                handle.write(encoded)
        except FileExistsError:
            raise FileExistsError(f"dataset version is immutable and already exists: {dataset_id}@{version}")
        full_manifest = {
            "schema_version": SCHEMA_VERSION, "dataset_id": dataset_id,
            "version": version, "purpose": purpose, "record_count": len(rows),
            "content_sha256": digest, "created_at": utc_now(),
            "provenance": "must_be_recorded_per_case", **(manifest or {}),
        }
        with self._connect() as c:
            c.execute("""INSERT INTO dataset_versions VALUES(?,?,?,?,?,?,?,?)""",
                      (dataset_id, version, purpose, str(path), len(rows), digest,
                       canonical_json(full_manifest), full_manifest["created_at"]))
        return {**full_manifest, "path": str(path)}

    def get_dataset(self, dataset_id: str, version: str) -> dict[str, Any]:
        with self._connect() as c:
            row = c.execute("SELECT * FROM dataset_versions WHERE dataset_id=? AND version=?",
                            (dataset_id, version)).fetchone()
        if not row:
            raise KeyError(f"unknown dataset {dataset_id}@{version}")
        result = dict(row)
        result["manifest"] = json.loads(result.pop("manifest_json"))
        return result

    def list_datasets(self) -> list[dict[str, Any]]:
        with self._connect() as c:
            rows = c.execute("SELECT dataset_id,version,purpose,path,record_count,content_sha256,created_at FROM dataset_versions ORDER BY dataset_id,created_at").fetchall()
        return [dict(r) for r in rows]

    def add_assessment(self, *, case_id: str, reviewer_id: str, expertise: str,
                       dimension: str, decision: str, confidence: float | None = None,
                       artifact_id: str | None = None, evidence: list[Any] | None = None,
                       assumptions: list[Any] | None = None, objections: list[Any] | None = None,
                       supersedes: str | None = None) -> dict[str, Any]:
        if not all(x.strip() for x in (case_id, reviewer_id, expertise, dimension, decision)):
            raise ValueError("case, reviewer, expertise, dimension, and decision are required")
        if confidence is not None and not 0 <= confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        item = {
            "assessment_id": str(uuid.uuid4()), "case_id": case_id,
            "artifact_id": artifact_id, "reviewer_id": reviewer_id,
            "expertise": expertise, "dimension": dimension, "decision": decision,
            "confidence": confidence, "evidence": evidence or [],
            "assumptions": assumptions or [], "objections": objections or [],
            "created_at": utc_now(), "supersedes": supersedes,
        }
        with self._connect() as c:
            c.execute("""INSERT INTO assessments VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (item["assessment_id"], case_id, artifact_id, reviewer_id, expertise,
                       dimension, decision, confidence, canonical_json(item["evidence"]),
                       canonical_json(item["assumptions"]), canonical_json(item["objections"]),
                       item["created_at"], supersedes))
        return item

    def assessments_for_case(self, case_id: str) -> list[dict[str, Any]]:
        with self._connect() as c:
            rows = c.execute("SELECT * FROM assessments WHERE case_id=? ORDER BY created_at", (case_id,)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            for source, target in (("evidence_json", "evidence"), ("assumptions_json", "assumptions"), ("objections_json", "objections")):
                item[target] = json.loads(item.pop(source))
            result.append(item)
        return result

    def agreement_report(self, case_id: str, dimension: str) -> dict[str, Any]:
        """Descriptive agreement only; never interprets consensus as correctness."""
        rows = [r for r in self.assessments_for_case(case_id) if r["dimension"] == dimension]
        # Use latest assessment per reviewer, retaining earlier records for audit.
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            latest[row["reviewer_id"]] = row
        decisions = [r["decision"] for r in latest.values()]
        counts: dict[str, int] = {}
        for d in decisions:
            counts[d] = counts.get(d, 0) + 1
        n = len(decisions)
        return {
            "case_id": case_id, "dimension": dimension,
            "reviewer_count": n, "decision_counts": counts,
            "raw_majority_share": (max(counts.values()) / n) if n else None,
            "unanimous": bool(n and len(counts) == 1),
            "confidence_mean": (sum(r["confidence"] for r in latest.values() if r["confidence"] is not None) /
                                len([r for r in latest.values() if r["confidence"] is not None]))
                               if any(r["confidence"] is not None for r in latest.values()) else None,
            "interpretation": "agreement is not evidence of correctness; inspect evidence, expertise, and outcome",
            "assessments": list(latest.values()),
        }

    def record_experiment(self, *, name: str, baseline_ref: str, candidate_ref: str,
                          dataset_id: str, dataset_version: str, metrics: dict[str, Any],
                          gate: dict[str, Any], status: str = "evaluated") -> dict[str, Any]:
        self.get_dataset(dataset_id, dataset_version)
        if not name.strip() or not baseline_ref.strip() or not candidate_ref.strip():
            raise ValueError("experiment name, baseline_ref, and candidate_ref are required")
        if baseline_ref == candidate_ref:
            raise ValueError("baseline_ref and candidate_ref must differ")
        if not isinstance(metrics, dict) or not isinstance(gate, dict):
            raise ValueError("metrics and gate must be JSON objects")
        if status not in {"evaluated", "blocked", "awaiting_human_approval", "approved", "rejected"}:
            raise ValueError("invalid experiment status")
        item = {"experiment_id": str(uuid.uuid4()), "name": name,
                "baseline_ref": baseline_ref, "candidate_ref": candidate_ref,
                "dataset_id": dataset_id, "dataset_version": dataset_version,
                "metrics": metrics, "gate": gate, "status": status,
                "created_at": utc_now()}
        with self._connect() as c:
            c.execute("""INSERT INTO experiments(experiment_id,name,baseline_ref,candidate_ref,dataset_id,dataset_version,metrics_json,gate_json,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                      (item["experiment_id"], name, baseline_ref, candidate_ref,
                       dataset_id, dataset_version, canonical_json(metrics),
                       canonical_json(gate), status, item["created_at"]))
        return item

    def list_experiments(self, *, limit: int = 100) -> list[dict[str, Any]]:
        if limit < 1 or limit > 10000:
            raise ValueError("limit must be between 1 and 10000")
        with self._connect() as c:
            rows = c.execute("SELECT * FROM experiments ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["metrics"] = json.loads(item.pop("metrics_json"))
            item["gate"] = json.loads(item.pop("gate_json"))
            result.append(item)
        return result

    def approve_experiment(self, experiment_id: str, *, approver: str,
                           rationale: str, decision: str) -> dict[str, Any]:
        if decision not in {"approved", "rejected"}:
            raise ValueError("decision must be approved or rejected")
        if not approver.strip() or not rationale.strip():
            raise ValueError("approver and rationale are required")
        with self._connect() as c:
            row = c.execute("SELECT * FROM experiments WHERE experiment_id=?", (experiment_id,)).fetchone()
            if not row:
                raise KeyError(experiment_id)
            if row["status"] not in {"evaluated", "awaiting_human_approval"}:
                raise PermissionError(f"experiment is not awaiting a decision (status={row['status']})")
            gate = json.loads(row["gate_json"])
            # Hard safety boundary: every required gate must explicitly pass.
            required = gate.get("required_checks", [])
            failed = [x for x in required if gate.get("checks", {}).get(x) is not True]
            if decision == "approved" and not required:
                raise PermissionError("approval blocked; experiment has no declared required_checks")
            if decision == "approved" and (failed or gate.get("regression_detected") is True):
                raise PermissionError(f"approval blocked; failed required checks: {failed or ['regression_detected']}")
            now = utc_now()
            c.execute("UPDATE experiments SET status=?,approved_by=?,approved_at=? WHERE experiment_id=?",
                      (decision, approver, now, experiment_id))
            c.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?,?)",
                      (str(uuid.uuid4()), "experiment", experiment_id, decision,
                       approver, rationale, now))
        return {"experiment_id": experiment_id, "decision": decision,
                "approver": approver, "approved_at": now}

    # ---- real-project learning evidence ---------------------------------

    @contextlib.contextmanager
    def _txn(self) -> Iterator[sqlite3.Connection]:
        """One BEGIN IMMEDIATE transaction; always commits or rolls back and closes."""
        conn = self._connect()
        conn.isolation_level = None  # explicit transaction control
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    @staticmethod
    def _stable_digest(payload: dict[str, Any], volatile: frozenset[str]) -> str:
        return sha256_text(canonical_json({k: v for k, v in payload.items() if k not in volatile}))

    @staticmethod
    def _matches(row: sqlite3.Row, digest: str, volatile: frozenset[str]) -> bool:
        if row["payload_sha256"] == digest:
            return True
        # Rows written by earlier schemas hashed the whole payload: recompute stably.
        try:
            return FIESStore._stable_digest(json.loads(row["payload_json"]), volatile) == digest
        except (ValueError, TypeError):
            return False

    def _insert_receipt(self, c: sqlite3.Connection, receipt: dict[str, Any]) -> dict[str, Any]:
        digest = self._stable_digest(receipt, RECEIPT_VOLATILE)
        existing = c.execute("SELECT * FROM milestone_receipts WHERE idempotency_key=?",
                             (receipt["idempotency_key"],)).fetchone()
        if existing:
            if not self._matches(existing, digest, RECEIPT_VOLATILE):
                raise ValueError("milestone receipt replay conflict: immutable evidence changed")
            return {**json.loads(existing["payload_json"]), "recorded_at": existing["recorded_at"], "duplicate": True}
        # Receipts written by the v1 key scheme (no milestone_kind in the key) must still dedupe
        # a retry of the same milestone under the v2 scheme.
        v1_key = sha256_text("milestone-v1:" + canonical_json(
            {k: receipt.get(k) for k in ("project_id", "source_kind", "source_id", "head_sha")}))
        legacy = c.execute("SELECT * FROM milestone_receipts WHERE idempotency_key=?", (v1_key,)).fetchone()
        if legacy is not None:
            try:
                legacy_kind = json.loads(legacy["payload_json"]).get("milestone_kind")
            except (ValueError, TypeError, AttributeError):
                legacy_kind = None
            if legacy_kind is not None and legacy_kind == receipt.get("milestone_kind"):
                return {**json.loads(legacy["payload_json"]), "recorded_at": legacy["recorded_at"], "duplicate": True}
        now = utc_now()
        c.execute(
            """INSERT INTO milestone_receipts
               (receipt_id,idempotency_key,project_id,source_kind,source_id,head_sha,
                payload_json,payload_sha256,created_at,recorded_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (receipt["receipt_id"], receipt["idempotency_key"], receipt["project_id"],
             receipt["source_kind"], receipt["source_id"], receipt["head_sha"], canonical_json(receipt),
             digest, receipt["created_at"], now))
        return {**receipt, "payload_sha256": digest, "recorded_at": now, "duplicate": False}

    def _insert_decision(self, c: sqlite3.Connection, decision: dict[str, Any]) -> dict[str, Any]:
        digest = self._stable_digest(decision, DECISION_VOLATILE)
        existing = c.execute("SELECT * FROM learning_decisions WHERE replay_key=?",
                             (decision["replay_key"],)).fetchone()
        if existing:
            if not self._matches(existing, digest, DECISION_VOLATILE):
                raise ValueError("learning decision replay conflict: immutable decision changed")
            return {**json.loads(existing["payload_json"]), "recorded_at": existing["recorded_at"], "duplicate": True}
        if decision["status"] not in LEARNING_STATUSES:
            raise ValueError("invalid learning decision status")
        if not c.execute("SELECT 1 FROM milestone_receipts WHERE receipt_id=?", (decision["receipt_id"],)).fetchone():
            raise ValueError("learning decision references an unknown milestone receipt")
        now = utc_now()
        c.execute(
            """INSERT INTO learning_decisions
               (decision_id,replay_key,receipt_id,status,reason,policy_hash,payload_json,
                payload_sha256,created_at,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (decision["decision_id"], decision["replay_key"], decision["receipt_id"],
             decision["status"], decision["reason"], decision["policy_hash"], canonical_json(decision),
             digest, decision["created_at"], now))
        return {**decision, "payload_sha256": digest, "recorded_at": now, "duplicate": False}

    @staticmethod
    def _latest_decision(c: sqlite3.Connection, receipt_id: str) -> Optional[sqlite3.Row]:
        return c.execute("SELECT * FROM learning_decisions WHERE receipt_id=? ORDER BY rowid DESC LIMIT 1",
                         (receipt_id,)).fetchone()

    def record_milestone_receipt(self, receipt: dict[str, Any]) -> dict[str, Any]:
        """Insert an immutable receipt once. Replays with the same key and stable
        payload (timestamps/budget ignored) return the FIRST stored row."""
        with self._txn() as c:
            return self._insert_receipt(c, receipt)

    def record_learning_decision(self, decision: dict[str, Any]) -> dict[str, Any]:
        """Insert one deterministic decision for a replay key."""
        with self._txn() as c:
            return self._insert_decision(c, decision)

    def record_milestone_and_decision(self, receipt: dict[str, Any], decide_fn: Callable[[dict[str, Any]], dict[str, Any]]
                                      ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Receipt and decision in ONE transaction: both persist or neither does.

        A duplicate receipt that already has a decision keeps that decision (decisions
        are computed at capture/attach time and are not retroactively recomputed)."""
        with self._txn() as c:
            stored = self._insert_receipt(c, receipt)
            latest = self._latest_decision(c, stored["receipt_id"]) if stored["duplicate"] else None
            if latest is not None:
                decision = {**json.loads(latest["payload_json"]), "recorded_at": latest["recorded_at"], "duplicate": True}
            else:
                decision = self._insert_decision(c, decide_fn(stored))
            return stored, decision

    def get_milestone_receipt(self, receipt_id: str) -> Optional[dict[str, Any]]:
        with self._txn_ro() as c:
            row = c.execute("SELECT * FROM milestone_receipts WHERE receipt_id=?", (receipt_id,)).fetchone()
        return None if row is None else {**json.loads(row["payload_json"]), "recorded_at": row["recorded_at"]}

    @contextlib.contextmanager
    def _txn_ro(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    @staticmethod
    def _finding_row(r: sqlite3.Row) -> dict[str, Any]:
        item = json.loads(r["payload_json"])
        return {"finding_id": r["finding_id"], "receipt_id": r["receipt_id"],
                "reviewer_client_id": r["reviewer_client_id"], "kind": r["kind"],
                "evidence_ref": r["evidence_ref"], "summary": item.get("summary", ""),
                "created_at": r["created_at"], "recorded_at": r["recorded_at"]}

    def list_learning_findings(self, receipt_id: str) -> list[dict[str, Any]]:
        with self._txn_ro() as c:
            rows = c.execute("SELECT * FROM learning_findings WHERE receipt_id=? ORDER BY rowid", (receipt_id,)).fetchall()
        return [self._finding_row(r) for r in rows]

    def record_findings_and_decision(self, receipt_id: str, findings: list[dict[str, Any]],
                                     decide_fn: Callable[[dict[str, Any], list[dict[str, Any]]], dict[str, Any]]
                                     ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Atomically attach reviewer findings and record the recomputed decision."""
        with self._txn() as c:
            row = c.execute("SELECT * FROM milestone_receipts WHERE receipt_id=?", (receipt_id,)).fetchone()
            if row is None:
                raise ValueError("unknown milestone receipt")
            receipt = {**json.loads(row["payload_json"]), "recorded_at": row["recorded_at"]}
            results = []
            for f in findings:
                digest = self._stable_digest(f, FINDING_VOLATILE)
                existing = c.execute("SELECT * FROM learning_findings WHERE finding_id=?", (f["finding_id"],)).fetchone()
                if existing:
                    if not self._matches(existing, digest, FINDING_VOLATILE):
                        raise ValueError("learning finding replay conflict: immutable finding changed")
                    results.append({"finding_id": f["finding_id"], "duplicate": True})
                    continue
                now = utc_now()
                c.execute(
                    """INSERT INTO learning_findings
                       (finding_id,receipt_id,reviewer_client_id,kind,evidence_ref,payload_json,
                        payload_sha256,created_at,recorded_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (f["finding_id"], receipt_id, f["reviewer_client_id"], f["kind"], f["evidence_ref"],
                     canonical_json(f), digest, f["created_at"], now))
                results.append({"finding_id": f["finding_id"], "duplicate": False})
            attached = [self._finding_row(r) for r in
                        c.execute("SELECT * FROM learning_findings WHERE receipt_id=? ORDER BY rowid", (receipt_id,))]
            decision = self._insert_decision(c, decide_fn(receipt, attached))
            return results, decision

    def list_learning_candidates(self, *, status: str | None = None, limit: int = 50,
                                 cursor: str | None = None) -> tuple[list[dict[str, Any]], str | None]:
        """Keyset pagination over the NEWEST decision per receipt joined to immutable receipts."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            raise ValueError("limit must be an integer between 1 and 200")
        if status is not None and status not in LEARNING_STATUSES:
            raise ValueError("invalid learning status filter")
        where: list[str] = ["d.rowid = (SELECT MAX(rowid) FROM learning_decisions WHERE receipt_id=d.receipt_id)"]
        args: list[Any] = []
        if status:
            where.append("d.status=?")
            args.append(status)
        with self._txn_ro() as c:
            if cursor:
                marker = c.execute(
                    """SELECT created_at,decision_id FROM learning_decisions
                       WHERE rowid = (SELECT MAX(rowid) FROM learning_decisions WHERE receipt_id =
                             (SELECT receipt_id FROM learning_decisions WHERE decision_id=?))""",
                    (cursor,)).fetchone()
                if not marker:
                    raise ValueError("unknown learning candidate cursor")
                where.append("(d.created_at < ? OR (d.created_at = ? AND d.decision_id < ?))")
                args.extend([marker["created_at"], marker["created_at"], marker["decision_id"]])
            query = """SELECT d.payload_json AS decision_json, r.payload_json AS receipt_json,
                              d.recorded_at AS decision_recorded_at
                       FROM learning_decisions d
                       JOIN milestone_receipts r ON r.receipt_id=d.receipt_id
                       WHERE """ + " AND ".join(where) + " ORDER BY d.created_at DESC,d.decision_id DESC LIMIT ?"
            args.append(limit + 1)
            rows = c.execute(query, tuple(args)).fetchall()
            more = len(rows) > limit
            rows = rows[:limit]
            result = []
            for row in rows:
                decision = json.loads(row["decision_json"])
                receipt = json.loads(row["receipt_json"])
                found = [self._finding_row(r) for r in c.execute(
                    "SELECT * FROM learning_findings WHERE receipt_id=? ORDER BY rowid", (decision.get("receipt_id"),))]
                result.append({
                    "decision_id": decision.get("decision_id"), "receipt_id": decision.get("receipt_id"),
                    "status": decision.get("status"), "reason": decision.get("reason", ""),
                    "policy_version": decision.get("policy_version"), "policy_hash": decision.get("policy_hash"),
                    "project_id": receipt.get("project_id"), "source_kind": receipt.get("source_kind"),
                    "source_id": receipt.get("source_id"), "base_sha": receipt.get("base_sha"),
                    "head_sha": receipt.get("head_sha"), "verification": receipt.get("verification"),
                    "independent_review": receipt.get("independent_review"),
                    "independent_gap_count": decision.get("independent_gap_count", 0),
                    "findings": [{k: f[k] for k in ("finding_id", "kind", "evidence_ref", "reviewer_client_id", "summary")}
                                 for f in found],
                    "evidence_refs": {
                        "tests": receipt.get("test_evidence_refs") or [],
                        "screenshots": receipt.get("screenshot_refs") or [],
                        "telemetry": receipt.get("telemetry_refs") or [],
                        "evaluations": receipt.get("evaluation_refs") or [],
                    },
                    "created_at": decision.get("created_at"), "recorded_at": row["decision_recorded_at"],
                    "handoff": decision.get("handoff") or {},
                })
        next_cursor = result[-1]["decision_id"] if more and result else None
        return result, next_cursor

    def summary(self) -> dict[str, Any]:
        with self._connect() as c:
            counts = {}
            for table in ("events", "dataset_versions", "assessments", "experiments", "approvals",
                          "milestone_receipts", "learning_decisions", "learning_findings"):
                counts[table] = c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        return {"schema_version": SCHEMA_VERSION, "database": str(self.db_path),
                "counts": counts, "datasets": self.list_datasets()}
