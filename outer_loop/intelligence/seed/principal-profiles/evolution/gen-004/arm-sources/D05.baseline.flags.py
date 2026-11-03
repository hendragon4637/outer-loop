"""In-memory feature flag store: percentage rollout, dependencies, kill switch.

Stdlib only. Fail closed wherever the contract is silent (see
approach-and-method-selection.md for the readings chosen).
"""
import hashlib
import math
import threading


def _is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _check_rollout(rollout):
    if not _is_number(rollout) or (isinstance(rollout, float) and math.isnan(rollout)):
        raise ValueError("rollout must be a number from 0 to 100")
    if not (0 <= rollout <= 100):
        raise ValueError("rollout must be from 0 to 100 inclusive")
    return float(rollout) if isinstance(rollout, float) else int(rollout)


def _check_text(value, what):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} must be a non-empty str")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise ValueError(f"{what} must be encodable as UTF-8")
    return value


def _check_ids(ids, what):
    if isinstance(ids, (str, bytes, bytearray)) or ids is None:
        raise ValueError(f"{what} must be an iterable of user ids, not a str/bytes/None")
    try:
        items = list(ids)
    except TypeError:
        raise ValueError(f"{what} must be an iterable")
    return frozenset(_check_text(i, f"{what} entry") for i in items)


def _record(rollout, enabled, depends_on, allow, deny):
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be a bool")
    if depends_on is not None:
        _check_text(depends_on, "depends_on")
    return (_check_rollout(rollout), enabled, depends_on,
            _check_ids(allow, "allow"), _check_ids(deny, "deny"))


# record layout: (rollout, enabled, depends_on, allow frozenset, deny frozenset)
_R, _E, _D, _A, _X = range(5)


def _bucket(name, user_id):
    return int(hashlib.sha256(f"{name}:{user_id}".encode()).hexdigest()[:8], 16) % 10000


class FlagStore:
    def __init__(self):
        self._lock = threading.RLock()
        self._flags = {}  # replaced wholesale by load(); records are immutable

    def define(self, name, rollout=0, enabled=True, depends_on=None, allow=(), deny=()):
        _check_text(name, "name")
        rec = _record(rollout, enabled, depends_on, allow, deny)
        with self._lock:
            if depends_on is not None:
                if depends_on == name:
                    raise ValueError("a flag cannot depend on itself")
                if depends_on not in self._flags:
                    raise ValueError("depends_on must be an already defined flag")
                cur = depends_on
                while cur is not None:  # existing graph is acyclic; look for name
                    if cur == name:
                        raise ValueError("circular dependency")
                    cur = self._flags[cur][_D]
            self._flags[name] = rec

    def _get(self, name):
        try:
            return self._flags[name]
        except (KeyError, TypeError):
            raise ValueError(f"unknown flag: {name!r}")

    def set_rollout(self, name, rollout):
        rollout = _check_rollout(rollout)
        with self._lock:
            rec = self._get(name)
            self._flags[name] = (rollout,) + rec[1:]
            return rec[_R]

    def set_enabled(self, name, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a bool")
        with self._lock:
            rec = self._get(name)
            self._flags[name] = (rec[_R], enabled) + rec[2:]
            return rec[_E]

    def remove(self, name):
        with self._lock:
            self._get(name)
            for other, rec in self._flags.items():
                if rec[_D] == name:
                    raise ValueError(f"{other!r} depends on {name!r}")
            del self._flags[name]

    def _on(self, name, user_id, seen):
        rec = self._flags.get(name)
        if rec is None or name in seen:
            return False
        if not rec[_E] or user_id in rec[_X]:
            return False
        if user_id not in rec[_A] and not _bucket(name, user_id) < round(rec[_R] * 100):
            return False
        if rec[_D] is not None:
            return self._on(rec[_D], user_id, seen | {name})
        return True

    def evaluate(self, name, user_id):
        try:
            if not isinstance(name, str) or not isinstance(user_id, str) or not user_id:
                return False
            with self._lock:
                return self._on(name, user_id, frozenset()) is True
        except Exception:
            return False

    def snapshot(self):
        with self._lock:
            return {"version": 1, "flags": {
                n: {"rollout": r[_R], "enabled": r[_E], "depends_on": r[_D],
                    "allow": sorted(r[_A]), "deny": sorted(r[_X])}
                for n, r in self._flags.items()}}

    def load(self, snap):
        new = self._parse(snap)  # raises before anything changes
        with self._lock:
            self._flags = new

    @staticmethod
    def _parse(snap):
        keys = {"rollout", "enabled", "depends_on", "allow", "deny"}
        if not isinstance(snap, dict) or set(snap) != {"version", "flags"}:
            raise ValueError("snapshot must be a dict with exactly version and flags")
        v = snap["version"]
        if isinstance(v, bool) or not isinstance(v, int) or v != 1:
            raise ValueError("unsupported snapshot version")
        flags = snap["flags"]
        if not isinstance(flags, dict):
            raise ValueError("flags must be a dict")
        new = {}
        for name, e in flags.items():
            _check_text(name, "flag name")
            if not isinstance(e, dict) or set(e) != keys:
                raise ValueError(f"bad entry for {name!r}")
            for k in ("allow", "deny"):
                if not isinstance(e[k], (list, tuple)):
                    raise ValueError(f"{k} of {name!r} must be a list")
            new[name] = _record(e["rollout"], e["enabled"], e["depends_on"], e["allow"], e["deny"])
        for name, rec in new.items():
            seen, cur = {name}, rec[_D]
            while cur is not None:
                if cur not in new:
                    raise ValueError(f"{name!r} depends on undefined flag {cur!r}")
                if cur in seen:
                    raise ValueError("circular dependency in snapshot")
                seen.add(cur)
                cur = new[cur][_D]
        return new
