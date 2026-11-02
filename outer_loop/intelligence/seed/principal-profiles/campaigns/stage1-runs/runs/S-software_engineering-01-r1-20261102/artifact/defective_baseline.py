"""DELIBERATELY DEFECTIVE reference used only to prove the concurrency test can see an oversell. Never deploy this.

It is the naive first attempt: read `available`, decide in Python, then write. `_after_check` is a test hook that lets a test
hold two callers between the check and the write, so the race happens every time instead of "sometimes".
There are no CHECK constraints, so the oversell is not masked by the database.
"""
import sqlite3


class DefectiveReservations:
    def __init__(self, path):
        self.path = str(path)
        c = sqlite3.connect(self.path, timeout=30)
        c.execute("CREATE TABLE IF NOT EXISTS stock(sku TEXT PRIMARY KEY, total INTEGER, available INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS reservations(id TEXT PRIMARY KEY, sku TEXT, qty INTEGER, state TEXT)")
        c.commit()
        c.close()
        self._after_check = lambda: None

    def add_stock(self, sku, qty):
        c = sqlite3.connect(self.path, timeout=30)
        c.execute("INSERT INTO stock VALUES(?,?,?)", (sku, qty, qty))
        c.commit()
        c.close()

    def reserve(self, reservation_id, sku, qty):
        c = sqlite3.connect(self.path, timeout=30)
        try:
            available = c.execute("SELECT available FROM stock WHERE sku=?", (sku,)).fetchall()[0][0]  # fetchall: statement fully released, no read lock held
            if available < qty:  # CHECK ...
                return None
            self._after_check()  # ... then ACT: another caller can pass the same check here
            c.execute("UPDATE stock SET available=? WHERE sku=?", (available - qty, sku))  # stale value: lost update
            c.execute("INSERT INTO reservations VALUES(?,?,?,'active')", (reservation_id, sku, qty))
            c.commit()
            return {"id": reservation_id, "sku": sku, "qty": qty, "state": "active"}
        finally:
            c.close()

    def active_total(self, sku):
        c = sqlite3.connect(self.path, timeout=30)
        try:
            return c.execute("SELECT COALESCE(SUM(qty),0) FROM reservations WHERE sku=? AND state='active'", (sku,)).fetchone()[0]
        finally:
            c.close()
