import hashlib
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

import migrate as M
from migrate import MigrationError, migrate, rollback


def mig(v, up, down=None, name=None):
    up = [up] if isinstance(up, str) else up
    if down is None:
        down = ["DROP TABLE t%d" % v]
    return {"version": v, "name": name or "m%d" % v, "up": up, "down": down}


def three():
    return [mig(1, "CREATE TABLE t1(a)"), mig(2, "CREATE TABLE t2(a)"),
            mig(3, ["CREATE TABLE t3(a)", "INSERT INTO t3 VALUES (1)"])]


def tables(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))


def hist(conn):
    return [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY 1")]


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")


class Validation(Base):
    def bad(self, ms, **kw):
        with self.assertRaises(ValueError):
            migrate(self.conn, ms, **kw)
        with self.assertRaises(ValueError):
            rollback(self.conn, ms, kw.get("target", 0))
        self.assertEqual(tables(self.conn), [])

    def test_shapes(self):
        ok = mig(1, "CREATE TABLE t1(a)")
        self.bad("x")
        self.bad(tuple([ok]))
        self.bad([dict(ok, version=0)])
        self.bad([dict(ok, version=True)])
        self.bad([dict(ok, version="1")])
        self.bad([ok, dict(ok)])  # duplicate
        self.bad([mig(2, "CREATE TABLE t2(a)"), ok])  # descending
        self.bad([dict(ok, name="")])
        self.bad([dict(ok, name=None)])
        self.bad([dict(ok, up=[])])
        self.bad([dict(ok, up="CREATE TABLE x(a)")])
        self.bad([dict(ok, up=["  "])])
        self.bad([dict(ok, down=["x", ""])])
        self.bad([dict(ok, down="DROP")])
        self.bad([{"version": 1, "name": "a", "up": ["SELECT 1"]}])
        self.bad(["nope"])
        self.bad([dict(ok, up=["SELECT '\ud800'"])])

    def test_empty_down_ok(self):
        self.assertEqual(migrate(self.conn, [mig(1, "CREATE TABLE t1(a)", [])]), [1])

    def test_target(self):
        ms = three()
        for t in (4, -1, True, 1.0, "1"):
            self.bad(ms, target=t)
        with self.assertRaises(ValueError):
            rollback(self.conn, ms, None)
        self.assertEqual(migrate(self.conn, ms, target=0), [])
        self.assertEqual(tables(self.conn), [])

    def test_not_callable_on_step(self):
        with self.assertRaises(ValueError):
            migrate(self.conn, three(), on_step=5)
        with self.assertRaises(ValueError):
            rollback(self.conn, three(), 0, on_step=5)
        self.assertEqual(tables(self.conn), [])


class Migrate(Base):
    def test_basic_and_checksum(self):
        ms = three()
        self.assertEqual(migrate(self.conn, ms), [1, 2, 3])
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1", "t2", "t3"])
        cs = self.conn.execute("SELECT checksum FROM schema_migrations WHERE version=3").fetchone()[0]
        self.assertEqual(cs, hashlib.sha256("\n".join(ms[2]["up"]).encode()).hexdigest())
        self.assertEqual(migrate(self.conn, ms), [])

    def test_target_partial_and_lower(self):
        ms = three()
        self.assertEqual(migrate(self.conn, ms, target=2), [1, 2])
        self.assertEqual(migrate(self.conn, ms, target=1), [])
        self.assertEqual(hist(self.conn), [1, 2])
        self.assertEqual(migrate(self.conn, ms), [3])

    def test_empty_list_creates_nothing(self):
        self.assertEqual(migrate(self.conn, []), [])
        self.assertEqual(tables(self.conn), [])

    def test_dry_run(self):
        ms = three()
        self.assertEqual(migrate(self.conn, ms, dry_run=True), [1, 2, 3])
        self.assertEqual(tables(self.conn), [])
        migrate(self.conn, ms, target=1)
        self.assertEqual(migrate(self.conn, ms, target=2, dry_run=True), [2])
        self.assertEqual(hist(self.conn), [1])

    def test_failure_atomic_ddl_and_earlier_stay(self):
        ms = three()
        ms[2]["up"] = ["CREATE TABLE t3(a)", "INSERT INTO nope VALUES (1)"]
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, ms)
        self.assertEqual(cm.exception.version, 3)
        self.assertIsInstance(cm.exception.__cause__, sqlite3.Error)
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1", "t2"])
        self.assertEqual(hist(self.conn), [1, 2])
        self.assertFalse(self.conn.in_transaction)

    def test_first_failure_leaves_no_history_table(self):
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, [mig(1, ["CREATE TABLE t1(a)", "BOGUS"])])
        self.assertEqual(cm.exception.version, 1)
        self.assertEqual(tables(self.conn), [])

    def test_multi_statement_string_is_error(self):
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, [mig(1, "CREATE TABLE t1(a); CREATE TABLE x(a)")])
        self.assertEqual(cm.exception.version, 1)
        self.assertEqual(tables(self.conn), [])

    def test_txn_control_refused(self):
        for s in ("COMMIT", "  /* c */ rollback", "-- x\nEND", "BEGIN"):
            with self.assertRaises(MigrationError):
                migrate(self.conn, [mig(1, ["CREATE TABLE t1(a)", s])])
            self.assertEqual(tables(self.conn), [])

    def test_deferred_fk_commit_failure(self):
        self.conn.execute("PRAGMA foreign_keys=ON")
        ms = [mig(1, ["CREATE TABLE p(id PRIMARY KEY)",
                      "CREATE TABLE c(pid REFERENCES p(id) DEFERRABLE INITIALLY DEFERRED)",
                      "INSERT INTO c VALUES (9)"], [])]
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, ms)
        self.assertEqual(cm.exception.version, 1)
        self.assertEqual(tables(self.conn), [])
        self.assertFalse(self.conn.in_transaction)


class OnStep(Base):
    def test_calls_and_order(self):
        calls = []
        migrate(self.conn, three(), on_step=lambda v, i: calls.append((v, i)))
        self.assertEqual(calls, [(1, 0), (2, 0), (3, 0), (3, 1)])

    def test_raise_propagates_unchanged_no_trace(self):
        class Boom(Exception):
            pass

        def step(v, i):
            if (v, i) == (3, 0):  # after DDL succeeded, before commit
                raise Boom()
        with self.assertRaises(Boom):
            migrate(self.conn, three(), on_step=step)
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1", "t2"])
        self.assertEqual(hist(self.conn), [1, 2])
        self.assertFalse(self.conn.in_transaction)

    def test_sqlite_error_from_on_step_not_wrapped(self):
        def step(v, i):
            raise sqlite3.OperationalError("mine")
        with self.assertRaises(sqlite3.OperationalError):
            migrate(self.conn, three(), on_step=step)
        self.assertEqual(tables(self.conn), [])

    def test_raise_after_last_statement_still_no_history(self):
        def step(v, i):
            raise RuntimeError
        with self.assertRaises(RuntimeError):
            migrate(self.conn, [mig(1, "CREATE TABLE t1(a)")], on_step=step)
        self.assertEqual(tables(self.conn), [])


class SourceConflict(Base):
    def test_edited_migration_refused(self):
        ms = three()
        migrate(self.conn, ms, target=2)
        ms[0]["up"] = ["CREATE TABLE t1(a, b)"]
        for fn in (lambda: migrate(self.conn, ms), lambda: migrate(self.conn, ms, target=1),
                   lambda: migrate(self.conn, ms, dry_run=True), lambda: rollback(self.conn, ms, 0)):
            with self.assertRaises(MigrationError) as cm:
                fn()
            self.assertEqual(cm.exception.version, 1)
        self.assertEqual(hist(self.conn), [1, 2])
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1", "t2"])

    def test_recorded_version_missing_from_list(self):
        ms = three()
        migrate(self.conn, ms)
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, ms[:2])
        self.assertEqual(cm.exception.version, 3)
        with self.assertRaises(MigrationError) as cm:
            rollback(self.conn, [ms[0], ms[2]], 0)
        self.assertEqual(cm.exception.version, 2)
        with self.assertRaises(MigrationError):
            migrate(self.conn, [])
        self.assertEqual(hist(self.conn), [1, 2, 3])

    def test_conflict_checked_even_when_up_to_date_and_above_target(self):
        ms = three()
        migrate(self.conn, ms)
        ms[2]["up"] = ["CREATE TABLE t3(b)"]
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, ms, target=1)
        self.assertEqual(cm.exception.version, 3)

    def test_name_change_alone_allowed(self):
        ms = three()
        migrate(self.conn, ms)
        ms[0]["name"] = "renamed"
        self.assertEqual(migrate(self.conn, ms), [])


class Rollback(Base):
    def test_basic(self):
        ms = three()
        migrate(self.conn, ms)
        self.assertEqual(rollback(self.conn, ms, 1), [3, 2])
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1"])
        self.assertEqual(hist(self.conn), [1])
        self.assertEqual(rollback(self.conn, ms, 1), [])
        self.assertEqual(rollback(self.conn, ms, 0), [1])
        self.assertEqual(migrate(self.conn, ms), [1, 2, 3])

    def test_no_history_table_creates_nothing(self):
        self.assertEqual(rollback(self.conn, three(), 0), [])
        self.assertEqual(tables(self.conn), [])

    def test_down_failure(self):
        ms = three()
        ms[1]["down"] = ["DROP TABLE t2", "DROP TABLE missing"]
        migrate(self.conn, ms)
        with self.assertRaises(MigrationError) as cm:
            rollback(self.conn, ms, 0)
        self.assertEqual(cm.exception.version, 2)
        self.assertEqual(hist(self.conn), [1, 2])  # 3 undone, 2 intact
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1", "t2"])
        self.assertFalse(self.conn.in_transaction)

    def test_on_step_raise_keeps_applied(self):
        ms = three()
        migrate(self.conn, ms)

        def step(v, i):
            if v == 2:
                raise KeyError("x")
        with self.assertRaises(KeyError):
            rollback(self.conn, ms, 0, on_step=step)
        self.assertEqual(hist(self.conn), [1, 2])
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1", "t2"])

    def test_empty_down_refused_before_any_change(self):
        ms = three()
        ms[1]["down"] = []
        migrate(self.conn, ms)
        with self.assertRaises(MigrationError) as cm:
            rollback(self.conn, ms, 0)
        self.assertEqual(cm.exception.version, 2)
        self.assertEqual(hist(self.conn), [1, 2, 3])
        self.assertEqual(rollback(self.conn, ms, 2), [3])  # above the irreversible one is fine


class StateTransitionGap(Base):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.conn = sqlite3.connect(self.path)
        self.other = sqlite3.connect(self.path)

    def tearDown(self):
        self.conn.close()
        self.other.close()
        os.unlink(self.path)

    def test_stale_migrate_skips_recorded(self):
        ms = three()
        real = M._history
        calls = {"n": 0}

        def stale(c):
            calls["n"] += 1
            if calls["n"] == 1:  # lock-free pre-read: before the other runner finishes
                return {}
            return real(c)
        # other runner applies everything between our stale read and our turn
        migrate(self.other, ms)
        with mock.patch.object(M, "_history", stale):
            self.assertEqual(migrate(self.conn, ms), [])
        self.assertEqual(hist(self.conn), [1, 2, 3])

    def test_stale_rollback_skips_gone(self):
        ms = three()
        migrate(self.conn, ms)
        real = M._history
        calls = {"n": 0}

        def stale(c):
            calls["n"] += 1
            if calls["n"] == 1:
                return real(c)
            return real(c)
        rollback(self.other, ms, 0)
        # stale first read claims everything is still applied
        snap = {1: ("m1", hashlib.sha256(b"CREATE TABLE t1(a)").hexdigest()),
                2: ("m2", hashlib.sha256(b"CREATE TABLE t2(a)").hexdigest()),
                3: ("m3", hashlib.sha256("\n".join(ms[2]["up"]).encode()).hexdigest())}
        seq = iter([snap])

        def fake(c):
            return next(seq, None) or real(c)
        with mock.patch.object(M, "_history", fake):
            self.assertEqual(rollback(self.conn, ms, 0), [])
        self.assertEqual(tables(self.conn), ["schema_migrations"])

    def test_restart_resumes_from_history(self):
        ms = three()

        def step(v, i):
            if v == 3:
                raise RuntimeError("crash")
        with self.assertRaises(RuntimeError):
            migrate(self.conn, ms, on_step=step)
        fresh = sqlite3.connect(self.path)
        self.assertEqual(migrate(fresh, ms), [3])
        fresh.close()

    def test_concurrent_runners_apply_once(self):
        ms = [mig(i, "CREATE TABLE t%d(a)" % i) for i in range(1, 9)]
        results, errors = [], []
        barrier = threading.Barrier(6)

        def run():
            c = sqlite3.connect(self.path)
            try:
                barrier.wait()
                results.append(migrate(c, ms))
            except Exception as e:  # pragma: no cover
                errors.append(e)
            finally:
                c.close()
        ts = [threading.Thread(target=run) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        flat = sorted(v for r in results for v in r)
        self.assertEqual(flat, list(range(1, 9)))
        self.assertEqual(hist(self.conn), list(range(1, 9)))

    def test_waits_for_write_lock(self):
        holder = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        holder.execute("BEGIN IMMEDIATE")
        threading.Timer(1.0, lambda: holder.execute("COMMIT")).start()
        c = sqlite3.connect(self.path, timeout=0.01)
        self.assertEqual(migrate(c, three()), [1, 2, 3])
        self.assertEqual(c.execute("PRAGMA busy_timeout").fetchone()[0], 10)  # restored
        c.close()
        holder.close()


class ConnectionState(unittest.TestCase):
    def test_isolation_levels_restored(self):
        for iso in (None, "", "DEFERRED", "IMMEDIATE", "EXCLUSIVE"):
            conn = sqlite3.connect(":memory:", isolation_level=iso)
            ms = three()
            migrate(conn, ms)
            self.assertEqual(conn.isolation_level, iso)
            self.assertFalse(conn.in_transaction)
            rollback(conn, ms, 0)
            self.assertEqual(conn.isolation_level, iso)
            ms[2]["up"] = ["BOGUS"]
            with self.assertRaises(MigrationError):
                migrate(conn, ms)
            self.assertEqual(conn.isolation_level, iso)
            self.assertFalse(conn.in_transaction)
            conn.execute("SELECT 1")  # still usable
            with self.assertRaises(ValueError):
                migrate(conn, "x")
            self.assertEqual(conn.isolation_level, iso)

    def test_open_caller_transaction_refused_untouched(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE mine(a)")
        conn.execute("INSERT INTO mine VALUES (1)")
        self.assertTrue(conn.in_transaction)
        with self.assertRaises(MigrationError):
            migrate(conn, three())
        self.assertTrue(conn.in_transaction)
        conn.rollback()
        self.assertEqual(tables(conn), ["mine"])
        self.assertEqual(conn.execute("SELECT count(*) FROM mine").fetchone()[0], 0)
        self.assertEqual(conn.isolation_level, "")

    def test_state_after_failure_in_file_db(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            conn = sqlite3.connect(path)
            with self.assertRaises(MigrationError):
                migrate(conn, [mig(1, "BOGUS")])
            self.assertFalse(conn.in_transaction)
            self.assertEqual(migrate(conn, three()), [1, 2, 3])
            conn.close()
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
