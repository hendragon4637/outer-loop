"""Mutation check: every mutant of ratelimit.py must be killed by test_ratelimit.py (a surviving mutant = weak tests)."""
import pathlib, subprocess, sys, tempfile, shutil

HERE = pathlib.Path(__file__).resolve().parent
SRC = (HERE / "ratelimit.py").read_text()
MUTANTS = {
    "no capacity cap": ("min(self._capacity, b[0] + (now - b[1]) * self._rate)", "b[0] + (now - b[1]) * self._rate"),
    "deny at exactly enough tokens": ("if b[0] < cost:", "if b[0] <= cost:"),
    "backwards clock remembered": ("elif now > b[1]:", "elif now != b[1]:"),
    "denied call consumes": ("            if b[0] < cost:  # tokens never exceed capacity, so this also denies cost > capacity\n                return False\n            b[0] -= cost\n            return True",
                             "            b[0] -= cost\n            return b[0] >= 0"),
    "shared bucket for all keys": ("b = self._buckets.get(key)", "key = 0; b = self._buckets.get(key)"),
    "rate validation removed": ("if rate <= 0 or capacity <= 0:", "if capacity <= 0:"),
    "cost validation removed": ("if cost <= 0:", "if False:"),
    "retry_after off by rate": ("missing / self._rate", "missing"),
    "buckets start empty": ("[self._capacity, now]", "[0.0, now]"),
}
survivors = []
for name, (old, new) in MUTANTS.items():
    assert old in SRC, f"anchor missing for {name}"
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "ratelimit.py").write_text(SRC.replace(old, new))
    shutil.copy(HERE / "test_ratelimit.py", d)
    r = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_ratelimit"], cwd=d, capture_output=True, text=True)
    killed = r.returncode != 0
    print(f"{'killed  ' if killed else 'SURVIVED'} {name}")
    if not killed:
        survivors.append(name)
    shutil.rmtree(d)
print(f"{len(MUTANTS) - len(survivors)}/{len(MUTANTS)} mutants killed")
sys.exit(1 if survivors else 0)
