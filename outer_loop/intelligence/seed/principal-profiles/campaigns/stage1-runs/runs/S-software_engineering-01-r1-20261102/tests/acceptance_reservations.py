"""Acceptance tests A1-A6 for artifact/reservations.py (run: python3 tests/acceptance_reservations.py ; named acceptance_* so a bare `pytest` at the repo root does not collect it).

AUTHOR NOTE: written by the same worker that wrote the implementation, so this is NOT author-independent evidence. It becomes
independent only when re-run by a separate evaluator (second machine counts as separate environment, not separate author).
"""
import json
import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ART = Path(__file__).resolve().parents[1] / "artifact"
sys.path.insert(0, str(ART))
from reservations import ConflictError, ReservationService, UnknownSku  # noqa: E402
from defective_baseline import DefectiveReservations  # noqa: E402

PROC_WORKER = r"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from reservations import ReservationService
db, go, tag, attempts = sys.argv[2], Path(sys.argv[3]), sys.argv[4], int(sys.argv[5])
svc = ReservationService(db)
while not go.exists():
    time.sleep(0.005)
ok = sum(1 for i in range(attempts) if svc.reserve(f"{tag}-{i}", "WIDGET", 1) is not None)
print(json.dumps({"ok": ok}))
"""


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "inv.sqlite3")
        self.clock = Clock()
        self.svc = ReservationService(self.db, clock=self.clock)

    def assertBalanced(self, sku="WIDGET"):
        self.assertEqual(self.svc.invariant_violations(sku), [])


class SequentialBehaviour(Base):
    def test_reserve_until_empty_then_none(self):
        self.svc.add_stock("WIDGET", 3)
        self.assertEqual([self.svc.reserve(f"r{i}", "WIDGET", 1) is not None for i in range(5)], [True] * 3 + [False] * 2)
        self.assertEqual(self.svc.snapshot("WIDGET")["available"], 0)
        self.assertBalanced()

    def test_exact_boundary_and_one_over(self):
        self.svc.add_stock("WIDGET", 5)
        self.assertIsNone(self.svc.reserve("big", "WIDGET", 6))
        self.assertIsNotNone(self.svc.reserve("all", "WIDGET", 5))
        self.assertBalanced()

    def test_release_returns_stock_exactly_once(self):
        self.svc.add_stock("WIDGET", 4)
        self.svc.reserve("a", "WIDGET", 3)
        self.assertEqual(self.svc.release("a"), "released")
        self.assertEqual(self.svc.release("a"), "released")  # idempotent, no double credit
        self.assertEqual(self.svc.snapshot("WIDGET")["available"], 4)
        self.assertBalanced()

    def test_confirm_and_release_are_mutually_exclusive(self):
        self.svc.add_stock("WIDGET", 2)
        self.svc.reserve("c", "WIDGET", 1)
        self.svc.reserve("d", "WIDGET", 1)
        self.assertEqual(self.svc.confirm("c"), "confirmed")
        self.assertEqual(self.svc.release("c"), "confirmed")  # cannot release a confirmed one
        self.assertEqual(self.svc.release("d"), "released")
        self.assertEqual(self.svc.confirm("d"), "released")  # cannot confirm a released one
        self.assertEqual(self.svc.snapshot("WIDGET")["available"], 1)
        self.assertBalanced()

    def test_expiry_returns_stock_and_blocks_confirm(self):
        self.svc.add_stock("WIDGET", 1)
        self.svc.reserve("e", "WIDGET", 1, ttl_seconds=60)
        self.clock.t += 59
        self.assertIsNone(self.svc.reserve("e2", "WIDGET", 1))  # still held
        self.clock.t += 2
        self.assertEqual(self.svc.confirm("e"), "expired")
        self.assertIsNotNone(self.svc.reserve("e3", "WIDGET", 1))  # stock came back
        self.assertBalanced()

    def test_expire_due_sweeps_all_skus(self):
        for sku in ("A", "B"):
            self.svc.add_stock(sku, 2)
            self.svc.reserve("r-" + sku, sku, 2, ttl_seconds=10)
        self.clock.t += 10  # boundary: expires_at <= now counts as expired
        self.assertEqual(self.svc.expire_due(), 2)
        self.assertEqual([self.svc.snapshot(s)["available"] for s in ("A", "B")], [2, 2])

    def test_retry_is_idempotent_and_never_resurrects(self):
        self.svc.add_stock("WIDGET", 2)
        first = self.svc.reserve("x", "WIDGET", 2)
        self.assertEqual(self.svc.reserve("x", "WIDGET", 2)["id"], first["id"])
        self.assertEqual(self.svc.snapshot("WIDGET")["available"], 0)
        self.svc.release("x")
        self.assertEqual(self.svc.reserve("x", "WIDGET", 2)["state"], "released")  # not re-reserved
        self.assertEqual(self.svc.snapshot("WIDGET")["available"], 2)

    def test_id_reuse_with_other_parameters_conflicts(self):
        self.svc.add_stock("WIDGET", 5)
        self.svc.reserve("y", "WIDGET", 2)
        with self.assertRaises(ConflictError):
            self.svc.reserve("y", "WIDGET", 3)
        self.assertEqual(self.svc.snapshot("WIDGET")["available"], 3)

    def test_invalid_input_changes_nothing(self):
        self.svc.add_stock("WIDGET", 5)
        before = self.svc.snapshot("WIDGET")
        for qty in (0, -1, True, 1.5, "2", None):
            with self.assertRaises(ValueError):
                self.svc.reserve("z", "WIDGET", qty)
        for rid in ("", None, 7):
            with self.assertRaises(ValueError):
                self.svc.reserve(rid, "WIDGET", 1)
        for ttl in (0, -5, True, "9"):
            with self.assertRaises(ValueError):
                self.svc.reserve("z", "WIDGET", 1, ttl_seconds=ttl)
        with self.assertRaises(UnknownSku):
            self.svc.reserve("z", "NOPE", 1)
        with self.assertRaises(KeyError):
            self.svc.confirm("never-existed")
        with self.assertRaises(ValueError):
            self.svc.add_stock("WIDGET", 0)
        self.assertEqual(self.svc.snapshot("WIDGET"), before)

    def test_model_based_random_sequence(self):
        """Compare the service with a trivially-correct in-memory model over 1500 random operations."""
        rnd = random.Random(20261102)
        avail = 40
        self.svc.add_stock("WIDGET", 40)
        live, nxt = {}, 0  # id -> (qty, state, expires)

        def model_expire():
            nonlocal avail
            for rid, (q, st, exp) in list(live.items()):
                if st == "active" and exp <= self.clock.t:
                    live[rid] = (q, "expired", exp)
                    avail += q

        for step in range(1500):
            op = rnd.choice(["reserve", "reserve", "release", "confirm", "tick"])
            model_expire()  # the service expires lazily on every touch of the SKU
            if op == "reserve":
                q, ttl, rid = rnd.randint(1, 6), rnd.choice([5, 30, 300]), f"m{nxt}"
                nxt += 1
                got = self.svc.reserve(rid, "WIDGET", q, ttl_seconds=ttl)
                if q <= avail:
                    avail -= q
                    live[rid] = (q, "active", self.clock.t + ttl)
                    self.assertIsNotNone(got, f"step {step}")
                else:
                    self.assertIsNone(got, f"step {step}")
            elif live and op in ("release", "confirm"):
                rid = rnd.choice(list(live))
                q, st, exp = live[rid]
                got = getattr(self.svc, op)(rid)
                if st == "active":
                    live[rid] = (q, "released" if op == "release" else "confirmed", exp)
                    avail += q if op == "release" else 0
                self.assertEqual(got, live[rid][1], f"step {step}")
            else:
                self.clock.t += rnd.choice([1, 10, 100])
            if step % 50 == 0:
                self.svc.expire_due()
                model_expire()
                self.assertEqual(self.svc.snapshot("WIDGET")["available"], avail, f"step {step}")
                self.assertBalanced()


class ConcurrentBehaviour(Base):
    def test_threads_never_oversell(self):
        self.svc.add_stock("WIDGET", 60)
        results, start = [], threading.Barrier(48)

        def work(n):
            start.wait()
            results.extend(self.svc.reserve(f"t{n}-{i}", "WIDGET", 1) is not None for i in range(4))

        ts = [threading.Thread(target=work, args=(n,)) for n in range(48)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(results), 192)
        self.assertEqual(sum(results), 60)  # exactly the stock: no oversell, no lost stock
        s = self.svc.snapshot("WIDGET")
        self.assertEqual((s["available"], s["active"]), (0, 60))
        self.assertBalanced()

    def test_processes_never_oversell(self):
        self.svc.add_stock("WIDGET", 90)
        go = Path(self.tmp.name) / "go"
        procs = [subprocess.Popen([sys.executable, "-c", PROC_WORKER, str(ART), self.db, str(go), f"p{n}", "40"],
                                  stdout=subprocess.PIPE, text=True) for n in range(6)]
        time.sleep(0.5)  # let every process open its connection
        go.touch()
        oks = [json.loads(p.communicate(timeout=120)[0])["ok"] for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 6)
        self.assertEqual(sum(oks), 90)  # 240 attempts, 90 units
        self.assertEqual(self.svc.snapshot("WIDGET")["active"], 90)
        self.assertBalanced()

    def test_concurrent_retries_of_one_id_reserve_once(self):
        self.svc.add_stock("WIDGET", 10)
        out, start = [], threading.Barrier(24)

        def work():
            start.wait()
            out.append(self.svc.reserve("same", "WIDGET", 3))

        ts = [threading.Thread(target=work) for _ in range(24)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(o is not None and o["id"] == "same" for o in out))
        self.assertEqual(self.svc.snapshot("WIDGET")["available"], 7)  # charged once
        self.assertBalanced()

    def test_mixed_operations_keep_books_balanced(self):
        self.svc.add_stock("WIDGET", 30)
        errors, start = [], threading.Barrier(16)

        def work(n):
            rnd = random.Random(n)
            start.wait()
            try:
                for i in range(25):
                    rid = f"w{n}-{i}"
                    if self.svc.reserve(rid, "WIDGET", rnd.randint(1, 3)) is not None:
                        rnd.choice([self.svc.confirm, self.svc.release, lambda r: None])(rid)
            except Exception as exc:  # noqa: BLE001 - any error is a failure of the service under contention
                errors.append(repr(exc))

        ts = [threading.Thread(target=work, args=(n,)) for n in range(16)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertBalanced()
        self.assertGreaterEqual(self.svc.snapshot("WIDGET")["available"], 0)


class OracleSensitivity(unittest.TestCase):
    def test_forced_race_oversells_the_defective_baseline(self):
        """Proves the oversell check can fail: with the forced interleaving the naive version sells 2 of 1."""
        with tempfile.TemporaryDirectory() as d:
            naive = DefectiveReservations(Path(d) / "naive.sqlite3")
            naive.add_stock("WIDGET", 1)
            gate = threading.Barrier(2, timeout=10)
            naive._after_check = gate.wait
            res = []
            ts = [threading.Thread(target=lambda n=n: res.append(naive.reserve(f"n{n}", "WIDGET", 1))) for n in range(2)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertEqual(sum(r is not None for r in res), 2)  # both "succeeded"
            self.assertEqual(naive.active_total("WIDGET"), 2)  # 2 reserved against stock of 1 -> oversold


if __name__ == "__main__":
    unittest.main()
