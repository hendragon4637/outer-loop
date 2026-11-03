import hashlib
import warnings
import os
import random
import sqlite3
import tempfile
import threading
import unittest

warnings.simplefilter("ignore")

from migrate import MigrationError, migrate, rollback


def cs(up):
    return hashlib.sha256("\n".join(up).encode()).hexdigest()


M1 = {"version": 1, "name": "users", "up": ["CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)", "INSERT INTO users(name) VALUES ('root')"], "down": ["DROP TABLE users"]}
M2 = {"version": 2, "name": "email", "up": ["ALTER TABLE users ADD COLUMN email TEXT", "UPDATE users SET email='root@example.com'"], "down": ["ALTER TABLE users DROP COLUMN email"]}
M3 = {"version": 3, "name": "orders", "up": ["CREATE TABLE orders(id INTEGER PRIMARY KEY, uid INTEGER)"], "down": ["DROP TABLE orders"]}
ALL = [M1, M2, M3]


def tables(c):
    return sorted(r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"))


def hist(c):
    if "schema_migrations" not in tables(c):
        return None
    return [tuple(r) for r in c.execute("SELECT version, name, checksum FROM schema_migrations ORDER BY version")]


def snapshot(c):
    out = {}
    for t in tables(c):
        out[t] = (c.execute(f"SELECT sql FROM sqlite_master WHERE name='{t}'").fetchone()[0], [tuple(r) for r in c.execute(f"SELECT * FROM {t}")])
    return out


def mem():
    return sqlite3.connect(":memory:")


class G_apply_basic(unittest.TestCase):
    def test_apply_all_and_history(self):
        c = mem()
        self.assertEqual(migrate(c, ALL), [1, 2, 3])
        self.assertEqual(hist(c), [(1, "users", cs(M1["up"])), (2, "email", cs(M2["up"])), (3, "orders", cs(M3["up"]))])
        self.assertEqual(c.execute("SELECT name, email FROM users").fetchall(), [("root", "root@example.com")])
        self.assertFalse(c.in_transaction)

    def test_idempotent(self):
        c = mem()
        migrate(c, ALL)
        before = snapshot(c)
        self.assertEqual(migrate(c, ALL), [])
        self.assertEqual(snapshot(c), before)

    def test_target_partial_then_rest(self):
        c = mem()
        self.assertEqual(migrate(c, ALL, target=2), [1, 2])
        self.assertEqual(tables(c), ["schema_migrations", "users"])
        self.assertEqual(migrate(c, ALL), [3])
        self.assertEqual(migrate(c, ALL, target=1), [])
        self.assertEqual(len(hist(c)), 3)

    def test_target_zero_applies_nothing_and_creates_nothing_required(self):
        c = mem()
        self.assertEqual(migrate(c, ALL, target=0), [])
        self.assertNotIn("users", tables(c))

    def test_empty_list(self):
        c = mem()
        self.assertEqual(migrate(c, []), [])
        self.assertEqual(migrate(c, [], dry_run=True), [])

    def test_dry_run_changes_nothing(self):
        c = mem()
        self.assertEqual(migrate(c, ALL, dry_run=True), [1, 2, 3])
        self.assertEqual(tables(c), [])
        migrate(c, ALL, target=1)
        before = snapshot(c)
        self.assertEqual(migrate(c, ALL, dry_run=True), [2, 3])
        self.assertEqual(migrate(c, ALL, target=2, dry_run=True), [2])
        self.assertEqual(snapshot(c), before)

    def test_new_migration_appended_later(self):
        c = mem()
        migrate(c, [M1])
        self.assertEqual(migrate(c, [M1, M2]), [2])

    def test_isolation_level_and_state_preserved(self):
        for iso in (None, "", "DEFERRED", "IMMEDIATE", "EXCLUSIVE"):
            c = mem()
            c.isolation_level = iso
            migrate(c, ALL)
            self.assertEqual(c.isolation_level, iso)
            self.assertFalse(c.in_transaction)
            c.execute("INSERT INTO orders(uid) VALUES (1)")
            c.commit()
            rollback(c, ALL, 2)
            self.assertEqual(c.isolation_level, iso)
            self.assertFalse(c.in_transaction)

    def test_connection_with_pending_user_data_is_still_usable_after_migrate(self):
        c = mem()
        migrate(c, [M1])
        c.execute("INSERT INTO users(name) VALUES ('later')")
        c.commit()
        self.assertEqual(c.execute("SELECT count(*) FROM users").fetchone()[0], 2)


class G_validation(unittest.TestCase):
    def bad_lists(self):
        ok = dict(M1)
        yield "tuple", (M1,)
        yield "dict", {"version": 1}
        yield "version0", [{**ok, "version": 0}]
        yield "versionneg", [{**ok, "version": -1}]
        yield "versionbool", [{**ok, "version": True}]
        yield "versionstr", [{**ok, "version": "1"}]
        yield "versionfloat", [{**ok, "version": 1.0}]
        yield "dupe", [M1, M1]
        yield "desc", [M2, M1]
        yield "noname", [{**ok, "name": ""}]
        yield "name_int", [{**ok, "name": 5}]
        yield "no_up", [{**ok, "up": []}]
        yield "up_str", [{**ok, "up": "CREATE TABLE x(a)"}]
        yield "up_blank", [{**ok, "up": ["  "]}]
        yield "up_nonstr", [{**ok, "up": [1]}]
        yield "down_str", [{**ok, "down": "DROP TABLE users"}]
        yield "down_blank", [{**ok, "down": [""]}]
        yield "missing_down", [{k: v for k, v in ok.items() if k != "down"}]
        yield "not_dict", [["x"]]

    def test_value_errors_touch_nothing(self):
        for name, migs in self.bad_lists():
            c = mem()
            with self.assertRaises(ValueError, msg=name):
                migrate(c, migs)
            with self.assertRaises(ValueError, msg=name):
                rollback(c, migs, 0)
            self.assertEqual(tables(c), [], msg=name)

    def test_empty_down_is_allowed(self):
        c = mem()
        self.assertEqual(migrate(c, [{**M1, "down": []}]), [1])

    def test_bad_target(self):
        for t in (99, -1, 1.5, "1", True, 4):
            c = mem()
            with self.assertRaises(ValueError, msg=repr(t)):
                migrate(c, ALL, target=t)
            self.assertEqual(tables(c), [])
        c = mem()
        migrate(c, ALL)
        for t in (None, 99, -1, "2", 1.0):
            with self.assertRaises(ValueError, msg=repr(t)):
                rollback(c, ALL, t)
        self.assertEqual(len(hist(c)), 3)

    def test_validation_precedes_everything_even_with_bad_history(self):
        c = mem()
        migrate(c, ALL)
        c.execute("UPDATE schema_migrations SET checksum='x' WHERE version=1")
        c.commit()
        with self.assertRaises(ValueError):
            migrate(c, [M2, M1])


class G_atomic_failure(unittest.TestCase):
    def test_sql_error_midway_rolls_back_whole_migration(self):
        bad = {"version": 2, "name": "bad", "up": ["CREATE TABLE t2(a)", "INSERT INTO t2 VALUES (1)", "INSERT INTO nope VALUES (1)"], "down": ["DROP TABLE t2"]}
        c = mem()
        with self.assertRaises(MigrationError) as cm:
            migrate(c, [M1, bad, M3])
        self.assertEqual(cm.exception.version, 2)
        self.assertIsInstance(cm.exception.__cause__, sqlite3.Error)
        self.assertEqual(tables(c), ["schema_migrations", "users"])
        self.assertEqual([h[0] for h in hist(c)], [1])
        self.assertFalse(c.in_transaction)

    def test_failing_first_migration_leaves_no_history_rows(self):
        bad = {"version": 1, "name": "bad", "up": ["CREATE TABLE t(a)", "THIS IS NOT SQL"], "down": []}
        c = mem()
        with self.assertRaises(MigrationError) as cm:
            migrate(c, [bad])
        self.assertEqual(cm.exception.version, 1)
        self.assertNotIn("t", tables(c))
        self.assertIn(hist(c), (None, []))

    def test_constraint_violation_after_ddl_rolls_back_ddl_and_data(self):
        bad = {"version": 2, "name": "c", "up": ["ALTER TABLE users ADD COLUMN age INTEGER", "INSERT INTO users(id, name) VALUES (1, 'dup')"], "down": []}
        c = mem()
        migrate(c, [M1])
        before = snapshot(c)
        with self.assertRaises(MigrationError):
            migrate(c, [M1, bad])
        self.assertEqual(snapshot(c), before)

    def test_on_step_raise_at_every_index_leaves_no_trace(self):
        m = {"version": 2, "name": "multi", "up": ["CREATE TABLE a(x)", "INSERT INTO a VALUES (1)", "CREATE TABLE b(y)", "INSERT INTO a VALUES (2)"], "down": []}
        for k in range(4):
            c = mem()
            migrate(c, [M1])
            before = snapshot(c)
            calls = []

            def step(v, i, k=k):
                calls.append((v, i))
                if v == 2 and i == k:
                    raise KeyError("stop")

            with self.assertRaises(KeyError):
                migrate(c, [M1, m], on_step=step)
            self.assertEqual(snapshot(c), before, msg=k)
            self.assertEqual(calls, [(2, j) for j in range(k + 1)])
            self.assertFalse(c.in_transaction)
            self.assertEqual(migrate(c, [M1, m]), [2])

    def test_on_step_error_is_not_wrapped(self):
        err = RuntimeError("boom")

        def step(v, i):
            raise err

        c = mem()
        with self.assertRaises(RuntimeError) as cm:
            migrate(c, [M1], on_step=step)
        self.assertIs(cm.exception, err)

    def test_on_step_sees_every_statement_in_order_and_commits_after(self):
        seen = []
        c = mem()
        migrate(c, ALL, on_step=lambda v, i: seen.append((v, i)))
        self.assertEqual(seen, [(1, 0), (1, 1), (2, 0), (2, 1), (3, 0)])

    def test_earlier_migrations_stay_when_a_later_one_fails(self):
        c = mem()
        with self.assertRaises(KeyError):
            migrate(c, ALL, on_step=lambda v, i: (_ for _ in ()).throw(KeyError("x")) if v == 3 else None)
        self.assertEqual([h[0] for h in hist(c)], [1, 2])
        self.assertNotIn("orders", tables(c))

    def test_recovery_after_failure_with_fixed_migration(self):
        bad = {"version": 2, "name": "email", "up": ["ALTER TABLE users ADD COLUMN email TEXT", "BROKEN"], "down": []}
        c = mem()
        with self.assertRaises(MigrationError):
            migrate(c, [M1, bad])
        self.assertEqual(migrate(c, [M1, M2]), [2])
        self.assertEqual(hist(c)[1], (2, "email", cs(M2["up"])))

    def test_failure_does_not_leave_connection_in_transaction_for_all_isolation_levels(self):
        for iso in (None, "", "DEFERRED", "IMMEDIATE"):
            c = mem()
            c.isolation_level = iso
            with self.assertRaises(MigrationError):
                migrate(c, [{"version": 1, "name": "x", "up": ["CREATE TABLE a(x)", "BAD SQL"], "down": []}])
            self.assertFalse(c.in_transaction)
            self.assertEqual(c.isolation_level, iso)
            c.execute("CREATE TABLE later(z)")
            c.commit()


class G_drift_unknown(unittest.TestCase):
    def test_edited_applied_migration_is_refused_before_anything_runs(self):
        c = mem()
        migrate(c, [M1, M2])
        edited = {**M1, "up": ["CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT, extra TEXT)"]}
        before = snapshot(c)
        with self.assertRaises(MigrationError) as cm:
            migrate(c, [edited, M2, M3])
        self.assertEqual(cm.exception.version, 1)
        self.assertEqual(snapshot(c), before)
        self.assertNotIn("orders", tables(c))

    def test_unknown_applied_version_is_refused(self):
        c = mem()
        migrate(c, ALL)
        before = snapshot(c)
        with self.assertRaises(MigrationError) as cm:
            migrate(c, [M1, M2])
        self.assertEqual(cm.exception.version, 3)
        self.assertEqual(snapshot(c), before)

    def test_rollback_refuses_drift_and_unknown(self):
        c = mem()
        migrate(c, ALL)
        before = snapshot(c)
        with self.assertRaises(MigrationError) as cm:
            rollback(c, [M1, {**M2, "up": ["ALTER TABLE users ADD COLUMN e2 TEXT"]}, M3], 0)
        self.assertEqual(cm.exception.version, 2)
        with self.assertRaises(MigrationError) as cm:
            rollback(c, [M1, M2], 0)
        self.assertEqual(cm.exception.version, 3)
        self.assertEqual(snapshot(c), before)

    def test_drift_detected_even_when_nothing_is_pending(self):
        c = mem()
        migrate(c, [M1])
        with self.assertRaises(MigrationError):
            migrate(c, [{**M1, "up": ["CREATE TABLE users(id)"]}])

    def test_down_edits_do_not_count_as_drift(self):
        c = mem()
        migrate(c, [M1])
        self.assertEqual(migrate(c, [{**M1, "down": ["DROP TABLE users", "SELECT 1"]}]), [])

    def test_name_only_change_is_not_drift(self):
        c = mem()
        migrate(c, [M1])
        self.assertEqual(migrate(c, [{**M1, "name": "renamed"}]), [])


class G_rollback(unittest.TestCase):
    def test_rollback_descending_and_target(self):
        c = mem()
        migrate(c, ALL)
        order = []
        self.assertEqual(rollback(c, ALL, 1, on_step=lambda v, i: order.append((v, i))), [3, 2])
        self.assertEqual(order, [(3, 0), (2, 0)])
        self.assertEqual([h[0] for h in hist(c)], [1])
        self.assertEqual(tables(c), ["schema_migrations", "users"])
        self.assertEqual(rollback(c, ALL, 1), [])

    def test_rollback_to_zero_then_migrate_again(self):
        c = mem()
        migrate(c, ALL)
        self.assertEqual(rollback(c, ALL, 0), [3, 2, 1])
        self.assertEqual(tables(c), ["schema_migrations"])
        self.assertEqual(migrate(c, ALL), [1, 2, 3])

    def test_down_failure_keeps_that_version_and_earlier_undone_stay_undone(self):
        bad2 = {**M2, "down": ["ALTER TABLE users DROP COLUMN email", "BROKEN"]}
        c = mem()
        migrate(c, [M1, bad2, M3])
        with self.assertRaises(MigrationError) as cm:
            rollback(c, [M1, bad2, M3], 0)
        self.assertEqual(cm.exception.version, 2)
        self.assertEqual([h[0] for h in hist(c)], [1, 2])
        self.assertNotIn("orders", tables(c))
        cols = [r[1] for r in c.execute("PRAGMA table_info(users)")]
        self.assertIn("email", cols)
        self.assertFalse(c.in_transaction)

    def test_on_step_raise_during_rollback_leaves_migration_applied(self):
        c = mem()
        migrate(c, ALL)

        def step(v, i):
            if v == 2:
                raise KeyError("x")

        with self.assertRaises(KeyError):
            rollback(c, ALL, 0, on_step=step)
        self.assertEqual([h[0] for h in hist(c)], [1, 2])
        self.assertIn("email", [r[1] for r in c.execute("PRAGMA table_info(users)")])
        self.assertNotIn("orders", tables(c))

    def test_rollback_on_fresh_database_is_noop(self):
        c = mem()
        self.assertEqual(rollback(c, ALL, 0), [])
        self.assertEqual(tables(c), [])

    def test_empty_down_removes_only_history(self):
        m = {**M3, "down": []}
        c = mem()
        migrate(c, [M1, M2, m])
        self.assertEqual(rollback(c, [M1, M2, m], 2), [3])
        self.assertIn("orders", tables(c))
        self.assertEqual([h[0] for h in hist(c)], [1, 2])


class G_model_random(unittest.TestCase):
    def test_random_failures_match_model(self):
        rnd = random.Random(20261105)
        for seq in range(150):
            n = rnd.randint(2, 5)
            migs = [{"version": i + 1, "name": f"m{i}", "up": [f"CREATE TABLE t{i}(a)", f"INSERT INTO t{i} VALUES ({i})", f"INSERT INTO t{i} VALUES ({i + 10})"], "down": [f"DROP TABLE t{i}"]} for i in range(n)]
            c = mem()
            applied = []
            for round_ in range(6):
                op = rnd.choice(["up", "up", "down", "dry"])
                fail = rnd.choice([None, None, (rnd.randint(1, n), rnd.randint(0, 2))])
                tgt = rnd.randint(0, n)

                def step(v, i, fail=fail):
                    if fail and (v, i) == fail:
                        raise KeyError("f")

                if op == "up":
                    want = [m["version"] for m in migs if m["version"] not in applied and m["version"] <= tgt]
                    got = []
                    try:
                        got = migrate(c, migs, target=tgt, on_step=step)
                        applied += got
                    except KeyError:
                        ok = []
                        for v in want:
                            if fail and fail[0] == v:
                                break
                            ok.append(v)
                        applied += ok
                        got = ok
                    self.assertEqual(got, [v for v in want][: len(got)], msg=(seq, round_))
                elif op == "down":
                    want = sorted([v for v in applied if v > tgt], reverse=True)
                    try:
                        got = rollback(c, migs, tgt, on_step=step)
                        applied = [v for v in applied if v not in got]
                    except KeyError:
                        ok = []
                        for v in want:
                            if fail and fail[0] == v:
                                break
                            ok.append(v)
                        applied = [v for v in applied if v not in ok]
                else:
                    self.assertEqual(migrate(c, migs, target=tgt, dry_run=True), [m["version"] for m in migs if m["version"] not in applied and m["version"] <= tgt])
                self.assertEqual(sorted(h[0] for h in (hist(c) or [])), sorted(applied), msg=(seq, round_, op))
                have = [t for t in tables(c) if t.startswith("t")]
                self.assertEqual(sorted(have), sorted(f"t{v - 1}" for v in applied), msg=(seq, round_, op))
                for v in applied:
                    self.assertEqual(c.execute(f"SELECT count(*) FROM t{v - 1}").fetchone()[0], 2)
                self.assertFalse(c.in_transaction)


class G_concurrency_v6(unittest.TestCase):
    def test_parallel_runners_apply_each_migration_once(self):
        migs = [{"version": i, "name": f"m{i}", "up": [f"CREATE TABLE t{i}(a)", f"INSERT INTO log VALUES ({i})"], "down": []} for i in range(1, 7)]
        for _ in range(6):
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, "db.sqlite")
                boot = sqlite3.connect(path)
                boot.execute("CREATE TABLE log(v INTEGER)")
                boot.commit()
                boot.close()
                out, errs = [], []
                barrier = threading.Barrier(4)

                def runner():
                    c = sqlite3.connect(path)
                    barrier.wait()
                    try:
                        out.append(migrate(c, migs))
                    except BaseException as e:
                        errs.append(e)
                    finally:
                        c.close()

                ts = [threading.Thread(target=runner) for _ in range(4)]
                [t.start() for t in ts]
                [t.join() for t in ts]
                self.assertEqual(errs, [])
                flat = sorted(v for r in out for v in r)
                self.assertEqual(flat, [1, 2, 3, 4, 5, 6])
                c = sqlite3.connect(path)
                self.assertEqual(sorted(r[0] for r in c.execute("SELECT v FROM log")), [1, 2, 3, 4, 5, 6])
                self.assertEqual(len(hist(c)), 6)
                c.close()

    def test_parallel_rollback_undoes_each_once(self):
        migs = [{"version": i, "name": f"m{i}", "up": [f"CREATE TABLE t{i}(a)"], "down": [f"DROP TABLE t{i}", "INSERT INTO log VALUES (%d)" % i]} for i in range(1, 5)]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "db.sqlite")
            c = sqlite3.connect(path)
            c.execute("CREATE TABLE log(v INTEGER)")
            c.commit()
            migrate(c, migs)
            c.close()
            out, errs = [], []
            barrier = threading.Barrier(3)

            def runner():
                cc = sqlite3.connect(path)
                barrier.wait()
                try:
                    out.append(rollback(cc, migs, 0))
                except BaseException as e:
                    errs.append(e)
                finally:
                    cc.close()

            ts = [threading.Thread(target=runner) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(errs, [])
            self.assertEqual(sorted(v for r in out for v in r), [1, 2, 3, 4])
            c = sqlite3.connect(path)
            self.assertEqual(sorted(r[0] for r in c.execute("SELECT v FROM log")), [1, 2, 3, 4])

    def test_stale_runner_does_not_reapply(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "db.sqlite")
            b = sqlite3.connect(path)
            m = {"version": 1, "name": "x", "up": ["CREATE TABLE t(a)", "INSERT INTO t VALUES (1)"], "down": ["DROP TABLE t"]}
            gate = threading.Event()
            done = threading.Event()
            res = {}

            def slow_a():
                a = sqlite3.connect(path)

                def step(v, i):
                    if i == 0:
                        gate.set()
                        done.wait(timeout=0.3)
                res["a"] = migrate(a, [m], on_step=step)

            t = threading.Thread(target=slow_a)
            t.start()
            gate.wait(5)
            res["b"] = migrate(b, [m])
            done.set()
            t.join()
            self.assertEqual(sorted(res["a"] + res["b"]), [1])
            self.assertEqual(b.execute("SELECT count(*) FROM t").fetchone()[0], 1)

    def test_restart_after_crash_midway_resumes_from_history(self):
        migs = [M1, M2, M3]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "db.sqlite")
            c = sqlite3.connect(path)
            with self.assertRaises(KeyError):
                migrate(c, migs, on_step=lambda v, i: (_ for _ in ()).throw(KeyError("crash")) if (v, i) == (2, 1) else None)
            c.close()
            c = sqlite3.connect(path)
            self.assertEqual(migrate(c, migs), [2, 3])
            self.assertEqual(c.execute("SELECT email FROM users").fetchone()[0], "root@example.com")


if __name__ == "__main__":
    unittest.main()
