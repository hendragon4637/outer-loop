"""FROZEN mutation tool: how many AST mutants of an arm's module does the arm's OWN test suite (test_own.py) kill?
usage: mutate.py <arm_dir> <module.py> [--cap 40] [--seed 20261102] [--timeout 20]   -> JSON on stdout
Operators (deterministic, no model): comparison flip, `not` removal, and/or swap, +/- swap, int constant 0/1/2 -> +1.
Equivalent mutants survive, so a rate of 1.0 is not expected. Timeouts count as killed (a hang is an observable failure)."""
import ast
import json
import random
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CMP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
       ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
BIN = {ast.Add: ast.Sub, ast.Sub: ast.Add}
BOOL = {ast.And: ast.Or, ast.Or: ast.And}


def site(n):
    if isinstance(n, ast.Compare) and type(n.ops[0]) in CMP:
        return "cmp"
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
        return "not"
    if isinstance(n, ast.BoolOp):
        return "bool"
    if isinstance(n, ast.BinOp) and type(n.op) in BIN:
        return "bin"
    if isinstance(n, ast.Constant) and type(n.value) is int and n.value in (0, 1, 2):
        return "int"
    return None


class Mut(ast.NodeTransformer):
    def __init__(self, k):
        self.k, self.i = k, -1

    def generic_visit(self, n):
        kind = site(n)
        if kind:
            self.i += 1
            if self.i == self.k:
                if kind == "cmp":
                    n.ops[0] = CMP[type(n.ops[0])]()
                elif kind == "not":
                    return n.operand
                elif kind == "bool":
                    n.op = BOOL[type(n.op)]()
                elif kind == "bin":
                    n.op = BIN[type(n.op)]()
                else:
                    n.value += 1
                return n
        return super().generic_visit(n)


def count_sites(tree):
    return sum(1 for n in ast.walk(tree) if site(n))


def run_one(arm, module, k, timeout):
    tree = Mut(k).visit(ast.parse((arm / module).read_text(encoding="utf-8")))
    ast.fix_missing_locations(tree)
    with tempfile.TemporaryDirectory() as d:
        w = Path(d) / "arm"
        shutil.copytree(arm, w, ignore=shutil.ignore_patterns("__pycache__"))
        (w / module).write_text(ast.unparse(tree), encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, "-E", "-s", "-B", "-W", "ignore", "-m", "unittest", "test_own"], cwd=w,
                               capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
            return k, r.returncode != 0
        except subprocess.TimeoutExpired:
            return k, True


def main():
    a = sys.argv[1:]
    arm, module = Path(a[0]).resolve(), a[1]
    opt = {"--cap": 40, "--seed": 20261102, "--timeout": 20}
    for i in range(2, len(a), 2):
        opt[a[i]] = int(a[i + 1])
    n = count_sites(ast.parse((arm / module).read_text(encoding="utf-8")))
    ks = sorted(random.Random(opt["--seed"]).sample(range(n), min(opt["--cap"], n)))
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda k: run_one(arm, module, k, opt["--timeout"]), ks))
    killed = sum(1 for _, v in res if v)
    print(json.dumps({"sites": n, "tested": len(ks), "killed": killed, "survived": len(ks) - killed,
                      "rate": round(killed / len(ks), 4) if ks else 0.0, "survivor_sites": [k for k, v in res if not v]}))


if __name__ == "__main__":
    main()
