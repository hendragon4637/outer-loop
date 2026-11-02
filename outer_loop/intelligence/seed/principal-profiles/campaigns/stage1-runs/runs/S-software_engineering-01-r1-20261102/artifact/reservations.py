"""SQLite-backed inventory reservations that cannot oversell, across threads AND processes.

Design (see ../approach-and-method-selection.md): every mutating call runs in one `BEGIN IMMEDIATE` transaction on its own
connection, and stock is only decremented by a single conditional UPDATE (`available >= qty`). The schema also carries
CHECK constraints, so even a future buggy code path fails loudly instead of overselling.

Limits (known): one SQLite file on one host, single-writer throughput; not a distributed design. Expiry is lazy: stock held by
an expired reservation is returned the next time that SKU is touched or `expire_due()` runs.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from typing import Callable, Optional

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS stock(sku TEXT PRIMARY KEY, total INTEGER NOT NULL CHECK(total >= 0),"
    " available INTEGER NOT NULL CHECK(available >= 0 AND available <= total))",
    "CREATE TABLE IF NOT EXISTS reservations(id TEXT PRIMARY KEY, sku TEXT NOT NULL REFERENCES stock(sku),"
    " qty INTEGER NOT NULL CHECK(qty > 0),"
    " state TEXT NOT NULL CHECK(state IN ('active','confirmed','released','expired')),"
    " created_at REAL NOT NULL, expires_at REAL NOT NULL)",
    "CREATE INDEX IF NOT EXISTS reservations_sku_state ON reservations(sku, state)",
)


class ReservationError(Exception):
    pass


class UnknownSku(ReservationError):
    pass


class ConflictError(ReservationError):
    """Same reservation id reused with a different sku or quantity."""


def _positive_int(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


class ReservationService:
    def __init__(self, path, clock: Callable[[], float] = time.time, busy_timeout_s: float = 30.0):
        self.path, self.clock, self._timeout = str(path), clock, busy_timeout_s
        conn = sqlite3.connect(self.path, timeout=busy_timeout_s, isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            for stmt in SCHEMA:
                conn.execute(stmt)
        finally:
            conn.close()

    @contextmanager
    def _tx(self):
        conn = sqlite3.connect(self.path, timeout=self._timeout, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            conn.execute("BEGIN IMMEDIATE")  # takes the write lock first: no check-then-act window
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    @staticmethod
    def _expire(conn, now: float, sku: Optional[str] = None) -> int:
        q = "SELECT id, sku, qty FROM reservations WHERE state='active' AND expires_at <= ?" + (" AND sku = ?" if sku else "")
        rows = conn.execute(q, (now, sku) if sku else (now,)).fetchall()
        for r in rows:
            conn.execute("UPDATE reservations SET state='expired' WHERE id=?", (r["id"],))
            conn.execute("UPDATE stock SET available = available + ? WHERE sku=?", (r["qty"], r["sku"]))
        return len(rows)

    @staticmethod
    def _row(r) -> dict:
        return {"id": r["id"], "sku": r["sku"], "qty": r["qty"], "state": r["state"], "expires_at": r["expires_at"]}

    def add_stock(self, sku: str, qty: int) -> None:
        if not isinstance(sku, str) or not sku:
            raise ValueError("sku must be a non-empty string")
        _positive_int(qty, "qty")
        with self._tx() as c:
            c.execute("INSERT INTO stock(sku,total,available) VALUES(?,?,?) ON CONFLICT(sku) DO UPDATE SET"
                      " total = total + excluded.total, available = available + excluded.available", (sku, qty, qty))

    def reserve(self, reservation_id: str, sku: str, qty: int, ttl_seconds: float = 900) -> Optional[dict]:
        """Reserve `qty` of `sku`. Returns the reservation dict, or None if there is not enough stock.

        Idempotent on `reservation_id`: a retry with the same sku/qty returns the existing reservation in whatever state it is
        now (it never reserves twice, and never resurrects a released or expired one - use a new id for that).
        """
        if not isinstance(reservation_id, str) or not reservation_id:
            raise ValueError("reservation_id must be a non-empty string")
        _positive_int(qty, "qty")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, (int, float)) or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        with self._tx() as c:
            now = self.clock()
            existing = c.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
            if existing is not None:
                if existing["sku"] != sku or existing["qty"] != qty:
                    raise ConflictError(f"reservation {reservation_id!r} already exists with different parameters")
                self._expire(c, now, sku)
                return self._row(c.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone())
            if c.execute("SELECT 1 FROM stock WHERE sku=?", (sku,)).fetchone() is None:
                raise UnknownSku(sku)
            self._expire(c, now, sku)
            cur = c.execute("UPDATE stock SET available = available - ? WHERE sku=? AND available >= ?", (qty, sku, qty))
            if cur.rowcount == 0:
                return None
            c.execute("INSERT INTO reservations(id,sku,qty,state,created_at,expires_at) VALUES(?,?,?,'active',?,?)",
                      (reservation_id, sku, qty, now, now + ttl_seconds))
            return self._row(c.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone())

    def _get_for_update(self, c, reservation_id: str):
        r = c.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
        if r is None:
            raise KeyError(reservation_id)
        self._expire(c, self.clock(), r["sku"])
        return c.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()

    def confirm(self, reservation_id: str) -> str:
        """Returns the resulting state; 'confirmed' only if it was active and unexpired (or already confirmed)."""
        with self._tx() as c:
            r = self._get_for_update(c, reservation_id)
            if r["state"] == "active":
                c.execute("UPDATE reservations SET state='confirmed' WHERE id=?", (reservation_id,))
                return "confirmed"
            return r["state"]

    def release(self, reservation_id: str) -> str:
        """Returns stock exactly once. Confirmed or expired reservations are left as they are."""
        with self._tx() as c:
            r = self._get_for_update(c, reservation_id)
            if r["state"] == "active":
                c.execute("UPDATE reservations SET state='released' WHERE id=?", (reservation_id,))
                c.execute("UPDATE stock SET available = available + ? WHERE sku=?", (r["qty"], r["sku"]))
                return "released"
            return r["state"]

    def expire_due(self) -> int:
        with self._tx() as c:
            return self._expire(c, self.clock())

    def snapshot(self, sku: str) -> dict:
        with self._tx() as c:
            s = c.execute("SELECT * FROM stock WHERE sku=?", (sku,)).fetchone()
            if s is None:
                raise UnknownSku(sku)
            by = {r["state"]: r["q"] for r in c.execute(
                "SELECT state, COALESCE(SUM(qty),0) q FROM reservations WHERE sku=? GROUP BY state", (sku,))}
            return {"total": s["total"], "available": s["available"], "active": by.get("active", 0),
                    "confirmed": by.get("confirmed", 0), "released": by.get("released", 0), "expired": by.get("expired", 0)}

    def invariant_violations(self, sku: str) -> list[str]:
        """Conservation (A2) and never-oversell (A1). Empty list means the books balance."""
        s = self.snapshot(sku)
        out = []
        if s["available"] < 0:
            out.append("available < 0")
        if s["available"] + s["active"] + s["confirmed"] != s["total"]:
            out.append(f"conservation broken: {s}")
        return out
