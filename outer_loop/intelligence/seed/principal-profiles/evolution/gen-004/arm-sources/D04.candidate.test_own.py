import hashlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import migrate as mg
from migrate import MigrationError, migrate, rollback

HERE = os.path.dirname(os.path.abspath(__file__))


def M(v, up=None, down=None, name=None):
    return {"version": v, "name": name if name is not None else "m%s" % v,
            "up": up if up is not None else ["CREATE TABLE t%s(x)" % v],
            "down": down if down is not None else ["DROP TABLE t%s" % v]}


def three():
    return [M(1), M(2), M(3)]


def tables(conn):
    return sorted(r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"))


def hist(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version")]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "db.sqlite")
        self.conn = sqlite3.connect(self.path)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.conn.close)

    def other(self, **kw):
        c = sqlite3.connect(self.path, **kw)
        self.addCleanup(c.close)
        return c

    def assertClean(self, conn=None):
        conn = conn or self.other()
        self.assertEqual(tables(conn), [])

    def assertState(self, conn, iso):
        self.assertFalse(conn.in_transaction)
        self.assertEqual(conn.isolation_level, iso)
        self.assertEqual(conn.execute("select 1").fetchone(), (1,))


class TestValidation(Base):
    def bad(self, migs, target=None, fn=migrate):
        with self.assertRaises(ValueError):
            if fn is migrate:
                migrate(self.conn, migs, target)
            else:
                rollback(self.conn, migs, 0 if target is None else target)
        self.assertClean()

    def test_cases(self):
        cases = [
            "notalist", tuple(three()), [M(0)], [M(-1)], [M(True)], [M(1.0)], [M("1")],
            [M(2), M(1)], [M(1), M(1)], [M(1, name="")], [M(1, name=" ")], [M(1, name=5)],
            [M(1, up=[])], [M(1, up="x")], [M(1, up=("a",))], [M(1, up=["a", ""])],
            [M(1, up=["a", "  "])], [M(1, up=[1])], [M(1, down="x")], [M(1, down=[""])],
            [M(1, down=[None])], [M(1, down=("a",))], ["x"], [{"version": 1}],
            [M(1, up=["create table t(x) \udc80"])],
        ]
        for c in cases:
            for fn in (migrate, rollback):
                with self.subTest(case=repr(c)[:60], fn=fn.__name__):
                    self.bad(c, fn=fn)

    def test_targets(self):
        for t in (99, -1, True, 1.0, "1"):
            with self.subTest(t=t):
                self.bad(three(), t)
                self.bad(three(), t, fn=rollback)
        with self.assertRaises(ValueError):
            rollback(self.conn, three(), None)
        with self.assertRaises(ValueError):
            migrate(self.conn, three(), on_step=5)
        self.assertClean()

    def test_valid_edges(self):
        self.assertEqual(migrate(self.conn, []), [])
        self.assertEqual(migrate(self.conn, [], 0), [])
        self.assertEqual(migrate(self.conn, [M(5, down=[])]), [5])
        self.assertEqual(migrate(self.conn, [M(5, down=[])], 0), [])

    def test_valueerror_keeps_pending_caller_tx(self):
        self.conn.execute("CREATE TABLE keep(x)")
        self.conn.commit()
        self.conn.execute("INSERT INTO keep VALUES (1)")
        with self.assertRaises(ValueError):
            migrate(self.conn, "bad")
        self.assertTrue(self.conn.in_transaction)  # untouched by validation


class TestMigrate(Base):
    def test_basic_history_and_idempotent(self):
        ms = three()
        self.assertEqual(migrate(self.conn, ms), [1, 2, 3])
        self.assertEqual(migrate(self.conn, ms), [])
        h = hist(self.conn)
        self.assertEqual([r[0] for r in h], [1, 2, 3])
        self.assertEqual(h[0][2], hashlib.sha256(b"CREATE TABLE t1(x)").hexdigest())
        ms[0]["up"] = ["a", "b"]
        self.assertEqual(mg._validate(ms, None, False, None)[0].checksum,
                         hashlib.sha256(b"a\nb").hexdigest())

    def test_target(self):
        self.assertEqual(migrate(self.conn, three(), 2), [1, 2])
        self.assertEqual(migrate(self.conn, three(), 1), [])
        self.assertEqual(migrate(self.conn, three(), 0), [])
        self.assertEqual(len(hist(self.conn)), 2)
        self.assertEqual(migrate(self.conn, three()), [3])

    def test_gap_in_history_is_filled(self):
        migrate(self.conn, three())
        self.conn.execute("DELETE FROM schema_migrations WHERE version=2")
        self.conn.execute("DROP TABLE t2")
        self.conn.commit()
        self.assertEqual(migrate(self.conn, three()), [2])

    def test_failure_midway_keeps_earlier_migrations_only(self):
        ms = [M(1), M(2, up=["CREATE TABLE a(x)", "INSERT INTO a VALUES (1)",
                             "INSERT INTO nope VALUES (1)"]), M(3)]
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, ms)
        self.assertEqual(cm.exception.version, 2)
        self.assertIsInstance(cm.exception.__cause__, sqlite3.Error)
        c = self.other()
        self.assertEqual(tables(c), ["schema_migrations", "t1"])
        self.assertEqual([r[0] for r in hist(c)], [1])

    def test_first_migration_failure_leaves_no_history_table(self):
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, [M(1, up=["CREATE TABLE a(x)", "BOGUS"])])
        self.assertEqual(cm.exception.version, 1)
        self.assertClean()

    def test_two_statements_in_one_string_refused(self):
        with self.assertRaises(MigrationError):
            migrate(self.conn, [M(1, up=["CREATE TABLE a(x); CREATE TABLE b(x)"])])
        self.assertClean()

    def test_txn_control_statements_refused_and_atomic(self):
        for bad in ("COMMIT", " /*c*/ begin", "-- c\nEND", "ROLLBACK", "end transaction"):
            with self.subTest(bad=bad):
                with self.assertRaises(MigrationError) as cm:
                    migrate(self.conn, [M(1, up=["CREATE TABLE a(x)", bad])])
                self.assertEqual(cm.exception.version, 1)
                self.assertClean()
        # savepoints stay legal, and so do triggers containing BEGIN ... END
        migrate(self.conn, [M(1, up=["SAVEPOINT s", "CREATE TABLE a(x)", "RELEASE s"]),
                            M(2, up=["CREATE TABLE b(x)",
                                     "CREATE TRIGGER tr AFTER INSERT ON b BEGIN "
                                     "INSERT INTO a VALUES (1); END"])])

    def test_commit_failure_deferred_fk(self):
        self.conn.execute("PRAGMA foreign_keys=ON")
        up = ["CREATE TABLE p(id INTEGER PRIMARY KEY)",
              "CREATE TABLE c(pid REFERENCES p(id) DEFERRABLE INITIALLY DEFERRED)",
              "INSERT INTO c VALUES (42)"]
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, [M(1), M(2, up=up)])
        self.assertEqual(cm.exception.version, 2)
        self.assertState(self.conn, "")
        self.assertEqual(tables(self.other()), ["schema_migrations", "t1"])

    def test_history_insert_failure_and_history_tampering(self):
        base = [M(1)]
        migrate(self.conn, base)
        for up in (["DROP TABLE schema_migrations"],
                   ["DELETE FROM schema_migrations"],
                   ["UPDATE schema_migrations SET checksum='x'"],
                   ["INSERT INTO schema_migrations VALUES (9,'n','c')"],
                   ["ALTER TABLE schema_migrations ADD COLUMN z"]):
            with self.subTest(up=up):
                with self.assertRaises(MigrationError) as cm:
                    migrate(self.conn, base + [M(2, up=up)])
                self.assertEqual(cm.exception.version, 2)
                self.assertEqual([r[0] for r in hist(self.other())], [1])
        self.assertEqual(migrate(self.conn, base + [M(2)]), [2])

    def test_foreign_shaped_history_table_refused(self):
        self.conn.execute("CREATE TABLE schema_migrations(v)")
        self.conn.commit()
        with self.assertRaises(MigrationError):
            migrate(self.conn, three())
        self.assertEqual(tables(self.conn), ["schema_migrations"])


class TestOnStep(Base):
    def test_calls(self):
        calls = []
        ms = [M(1, up=["CREATE TABLE a(x)", "CREATE TABLE b(x)"], down=["DROP TABLE a"]), M(2)]
        migrate(self.conn, ms, on_step=lambda v, i: calls.append((v, i)))
        self.assertEqual(calls, [(1, 0), (1, 1), (2, 0)])
        calls.clear()
        rollback(self.conn, ms, 0, on_step=lambda v, i: calls.append((v, i)))
        self.assertEqual([c[0] for c in calls], [2, 1])

    def test_failure_at_each_step_every_isolation_level(self):
        ms = [M(1), M(2, up=["CREATE TABLE a(x)", "INSERT INTO a VALUES (1)",
                             "CREATE INDEX ia ON a(x)"]), M(3)]
        for iso in (None, "", "DEFERRED", "IMMEDIATE", "EXCLUSIVE"):
            for k in range(3):
                with self.subTest(iso=iso, k=k):
                    os.remove(self.path) if os.path.exists(self.path) else None
                    conn = sqlite3.connect(self.path, isolation_level=iso)
                    boom = RuntimeError("boom")

                    def step(v, i, boom=boom, k=k):
                        if (v, i) == (2, k):
                            raise boom
                    with self.assertRaises(RuntimeError) as cm:
                        migrate(conn, ms, on_step=step)
                    self.assertIs(cm.exception, boom)
                    self.assertState(conn, iso)
                    c = self.other()
                    self.assertEqual(tables(c), ["schema_migrations", "t1"])
                    self.assertEqual([r[0] for r in hist(c)], [1])
                    conn.close()

    def test_on_step_raising_sqlite_error_is_not_wrapped(self):
        def step(v, i):
            raise sqlite3.OperationalError("mine")
        with self.assertRaises(sqlite3.OperationalError):
            migrate(self.conn, three(), on_step=step)
        self.assertClean()

    def test_on_step_that_commits_is_refused(self):
        def step(v, i):
            self.conn.commit()  # ends our transaction behind our back
        with self.assertRaises(MigrationError):
            migrate(self.conn, [M(1)], on_step=step)

    def test_uncommitted_not_visible_during_step(self):
        seen = []

        def step(v, i):
            seen.append(tables(sqlite3.connect(self.path)))
        migrate(self.conn, [M(1)], on_step=step)
        self.assertEqual(seen, [[]])

    def test_rollback_step_failure_leaves_fully_applied(self):
        ms = [M(1), M(2, up=["CREATE TABLE a(x)", "CREATE TABLE b(x)"],
                  down=["DROP TABLE a", "DROP TABLE b"])]
        for k in range(2):
            with self.subTest(k=k):
                if os.path.exists(self.path):
                    os.remove(self.path)
                conn = sqlite3.connect(self.path)
                migrate(conn, ms)

                def step(v, i, k=k):
                    if (v, i) == (2, k):
                        raise KeyError("x")
                with self.assertRaises(KeyError):
                    rollback(conn, ms, 0, on_step=step)
                c = self.other()
                self.assertEqual(tables(c), ["a", "b", "schema_migrations", "t1"])
                self.assertEqual([r[0] for r in hist(c)], [1, 2])
                self.assertState(conn, "")
                conn.close()

    def test_rollback_earlier_undone_stay_undone(self):
        migrate(self.conn, three())

        def step(v, i):
            if v == 1:
                raise KeyError("x")
        with self.assertRaises(KeyError):
            rollback(self.conn, three(), 0, on_step=step)
        c = self.other()
        self.assertEqual([r[0] for r in hist(c)], [1])
        self.assertEqual(tables(c), ["schema_migrations", "t1"])


class TestDryRun(Base):
    def test_dry_run_changes_nothing(self):
        self.assertEqual(migrate(self.conn, three(), dry_run=True), [1, 2, 3])
        self.assertEqual(migrate(self.conn, three(), 2, dry_run=True), [1, 2])
        self.assertClean()
        migrate(self.conn, three(), 1)
        self.assertEqual(migrate(self.conn, three(), dry_run=True), [2, 3])
        self.assertEqual(len(hist(self.conn)), 1)
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1"])

    def test_dry_run_still_refuses_mismatch(self):
        migrate(self.conn, three())
        ms = three()
        ms[0]["up"] = ["CREATE TABLE zz(x)"]
        with self.assertRaises(MigrationError):
            migrate(self.conn, ms, dry_run=True)


class TestRollback(Base):
    def test_order_target_and_noop(self):
        migrate(self.conn, three())
        self.assertEqual(rollback(self.conn, three(), 3), [])
        self.assertEqual(rollback(self.conn, three(), 1), [3, 2])
        self.assertEqual(tables(self.conn), ["schema_migrations", "t1"])
        self.assertEqual(rollback(self.conn, three(), 0), [1])
        self.assertEqual(hist(self.conn), [])
        self.assertEqual(migrate(self.conn, three()), [1, 2, 3])

    def test_no_history_table_creates_nothing(self):
        self.assertEqual(rollback(self.conn, three(), 0), [])
        self.assertClean()

    def test_down_failure(self):
        ms = [M(1), M(2, down=["DROP TABLE t2", "DROP TABLE missing"]), M(3)]
        migrate(self.conn, ms)
        with self.assertRaises(MigrationError) as cm:
            rollback(self.conn, ms, 0)
        self.assertEqual(cm.exception.version, 2)
        self.assertIsInstance(cm.exception.__cause__, sqlite3.Error)
        c = self.other()
        self.assertEqual([r[0] for r in hist(c)], [1, 2])
        self.assertIn("t2", tables(c))
        self.assertNotIn("t3", tables(c))
        self.assertState(self.conn, "")

    def test_empty_down_refused_before_anything_is_undone(self):
        ms = [M(1, down=[]), M(2), M(3)]
        migrate(self.conn, ms)
        with self.assertRaises(MigrationError) as cm:
            rollback(self.conn, ms, 0)
        self.assertEqual(cm.exception.version, 1)
        self.assertEqual([r[0] for r in hist(self.conn)], [1, 2, 3])
        self.assertEqual(rollback(self.conn, ms, 1), [3, 2])  # irreversible one untouched

    def test_down_touching_history_refused(self):
        ms = [M(1), M(2, down=["DELETE FROM schema_migrations WHERE version=1",
                               "DROP TABLE t2"])]
        migrate(self.conn, ms)
        with self.assertRaises(MigrationError):
            rollback(self.conn, ms, 0)
        self.assertEqual([r[0] for r in hist(self.conn)], [1, 2])
        self.assertIn("t2", tables(self.conn))


class TestSourceConflict(Base):  # E1
    def test_checksum_mismatch_changes_nothing(self):
        migrate(self.conn, three(), 2)
        ms = three()
        ms[1]["up"] = ["CREATE TABLE edited(x)"]
        for fn, args in ((migrate, ()), (rollback, (0,))):
            with self.subTest(fn=fn.__name__):
                with self.assertRaises(MigrationError) as cm:
                    fn(self.conn, ms, *args)
                self.assertEqual(cm.exception.version, 2)
                self.assertEqual([r[0] for r in hist(self.conn)], [1, 2])
                self.assertEqual(tables(self.conn), ["schema_migrations", "t1", "t2"])
                self.assertState(self.conn, "")

    def test_mismatch_below_target_and_pending_not_applied(self):
        migrate(self.conn, three(), 1)
        ms = three()
        ms[0]["up"] = ["CREATE TABLE edited(x)"]
        with self.assertRaises(MigrationError) as cm:
            migrate(self.conn, ms)
        self.assertEqual(cm.exception.version, 1)
        self.assertEqual(len(hist(self.conn)), 1)

    def test_unknown_recorded_version(self):
        migrate(self.conn, three())
        for fn, args in ((migrate, ()), (rollback, (0,))):
            with self.subTest(fn=fn.__name__):
                with self.assertRaises(MigrationError) as cm:
                    fn(self.conn, three()[:2], *args)
                self.assertEqual(cm.exception.version, 3)
                self.assertEqual(len(hist(self.conn)), 3)
        with self.assertRaises(MigrationError):
            migrate(self.conn, [])

    def test_name_change_is_not_a_conflict(self):
        migrate(self.conn, three())
        ms = three()
        ms[0]["name"] = "renamed"
        self.assertEqual(migrate(self.conn, ms), [])
        self.assertEqual(hist(self.conn)[0][1], "m1")  # history never rewritten


class TestStaleActors(Base):  # E3
    def _race(self, fn, setup, then):
        """Run fn; right after its first history read, `then` runs on another connection."""
        real = mg._history
        n = {"c": 0}

        def patched(conn, version=None):
            r = real(conn, version)
            n["c"] += 1
            if n["c"] == 1:
                then()
            return r
        mg._history = patched
        try:
            return fn()
        finally:
            mg._history = real

    def test_stale_migrate_skips_recorded(self):
        b = self.other()
        out = self._race(lambda: migrate(self.conn, three()), None,
                         lambda: self.assertEqual(migrate(b, three()), [1, 2, 3]))
        self.assertEqual(out, [])
        self.assertEqual(len(hist(b)), 3)

    def test_stale_migrate_partially_overtaken(self):
        b = self.other()
        out = self._race(lambda: migrate(self.conn, three()), None,
                         lambda: migrate(b, three(), 2))
        self.assertEqual(out, [3])

    def test_stale_rollback_skips_gone(self):
        migrate(self.conn, three())
        b = self.other()
        out = self._race(lambda: rollback(self.conn, three(), 0), None,
                         lambda: self.assertEqual(rollback(b, three(), 1), [3, 2]))
        self.assertEqual(out, [1])
        self.assertEqual(hist(b), [])

    def test_stale_runner_sees_conflict_introduced_meanwhile(self):
        b = self.other()
        ms_bad = three()
        ms_bad[0]["up"] = ["CREATE TABLE other(x)"]
        with self.assertRaises(MigrationError) as cm:
            self._race(lambda: migrate(self.conn, ms_bad), None,
                       lambda: migrate(b, three(), 1))
        self.assertEqual(cm.exception.version, 1)

    def test_restart_after_crash_resumes(self):
        def crash(v, i):
            if v == 2:
                raise SystemExit(7)  # BaseException, like a kill
        with self.assertRaises(SystemExit):
            migrate(self.conn, three(), on_step=crash)
        self.conn.close()
        c = self.other()
        self.assertEqual(migrate(c, three()), [2, 3])

    def test_real_process_death_mid_migration(self):
        code = (
            "import os, sqlite3, sys\n"
            "sys.path.insert(0, %r)\n"
            "import migrate\n"
            "ms=[{'version':1,'name':'a','up':['CREATE TABLE a(x)'],'down':[]},"
            "{'version':2,'name':'b','up':['CREATE TABLE b(x)','INSERT INTO b VALUES (1)'],'down':[]}]\n"
            "c=sqlite3.connect(%r)\n"
            "def step(v,i):\n"
            "    if (v,i)==(2,1): os._exit(9)\n"
            "migrate.migrate(c, ms, on_step=step)\n" % (HERE, self.path))
        p = subprocess.run([sys.executable, "-c", code])
        self.assertEqual(p.returncode, 9)
        c = self.other()
        self.assertEqual(tables(c), ["a", "schema_migrations"])
        ms = [M(1, up=["CREATE TABLE a(x)"]), M(2, up=["CREATE TABLE b(x)", "INSERT INTO b VALUES (1)"])]
        self.assertEqual(migrate(c, ms), [2])
        self.assertEqual(c.execute("select count(*) from b").fetchone(), (1,))


class TestConnectionState(Base):
    def test_pending_caller_work_is_committed_not_lost(self):
        self.conn.execute("CREATE TABLE keep(x)")
        self.conn.commit()
        self.conn.execute("INSERT INTO keep VALUES (1)")
        self.assertTrue(self.conn.in_transaction)
        migrate(self.conn, three())
        self.assertState(self.conn, "")
        self.assertEqual(self.other().execute("select count(*) from keep").fetchone(), (1,))

    def test_settings_restored(self):
        conn = sqlite3.connect(self.path, isolation_level="EXCLUSIVE", timeout=0.25)
        conn.row_factory = sqlite3.Row
        conn.text_factory = bytes
        migrate(conn, three())
        rollback(conn, three(), 1)
        self.assertEqual(conn.isolation_level, "EXCLUSIVE")
        self.assertIs(conn.text_factory, bytes)
        self.assertIs(conn.row_factory, sqlite3.Row)
        self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 250)
        self.assertFalse(conn.in_transaction)
        conn.close()

    def test_memory_db_and_all_isolation(self):
        for iso in (None, "", "DEFERRED", "IMMEDIATE", "EXCLUSIVE"):
            c = sqlite3.connect(":memory:", isolation_level=iso)
            self.assertEqual(migrate(c, three()), [1, 2, 3])
            self.assertEqual(rollback(c, three(), 0), [3, 2, 1])
            self.assertState(c, iso)
            c.close()

    def test_autocommit_true(self):
        c = sqlite3.connect(self.path, autocommit=True)
        self.assertEqual(migrate(c, three()), [1, 2, 3])
        self.assertFalse(c.in_transaction)
        c.close()

    def test_usable_after_every_error(self):
        for fn in (lambda: migrate(self.conn, [M(1, up=["BOGUS"])]),
                   lambda: migrate(self.conn, "x")):
            with self.assertRaises(Exception):
                fn()
            self.assertState(self.conn, "")


class TestConcurrency(Base):
    def test_runners_apply_each_once(self):
        ms = [M(i) for i in range(1, 9)]
        n = 6
        results, errors = [None] * n, []
        barrier = threading.Barrier(n)

        def work(i):
            c = sqlite3.connect(self.path, timeout=0.05)
            try:
                barrier.wait()
                results[i] = migrate(c, ms)
            except BaseException as e:
                errors.append(e)
            finally:
                c.close()
        ts = [threading.Thread(target=work, args=(i,)) for i in range(n)]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        self.assertEqual(errors, [])
        flat = [v for r in results for v in r]
        self.assertEqual(sorted(flat), list(range(1, 9)))
        self.assertEqual(len(flat), len(set(flat)))
        self.assertEqual(len(hist(self.other())), 8)

    def test_waits_for_a_held_write_lock(self):
        holder = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        holder.execute("BEGIN IMMEDIATE")
        threading.Timer(1.2, lambda: holder.execute("COMMIT")).start()
        c = sqlite3.connect(self.path, timeout=0.05)
        t0 = time.time()
        self.assertEqual(migrate(c, three()), [1, 2, 3])
        self.assertGreater(time.time() - t0, 1.0)
        c.close()
        holder.close()

    def test_lock_never_released_raises_migration_error(self):
        old = mg._WAIT_MS
        mg._WAIT_MS = 200
        holder = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        holder.execute("BEGIN IMMEDIATE")
        try:
            c = sqlite3.connect(self.path, timeout=0.05)
            with self.assertRaises(MigrationError) as cm:
                migrate(c, three())
            self.assertEqual(cm.exception.version, 1)
            self.assertFalse(c.in_transaction)
            c.close()
        finally:
            mg._WAIT_MS = old
            holder.execute("ROLLBACK")
            holder.close()


if __name__ == "__main__":
    unittest.main()
