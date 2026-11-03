"""In-memory feature-flag store. Stdlib only. Fail closed on every open point."""
import hashlib
import math
import threading

_KEYS = ("rollout", "enabled", "depends_on", "allow", "deny")


def _nonempty_str(x):
    return isinstance(x, str) and len(x) > 0


def _check_rollout(r):
    if isinstance(r, bool) or not isinstance(r, (int, float)):
        raise ValueError("rollout must be a number")
    if isinstance(r, float) and math.isnan(r):
        raise ValueError("rollout is NaN")
    if not 0 <= r <= 100:
        raise ValueError("rollout must be within 0..100")
    return r


def _check_enabled(e):
    if not isinstance(e, bool):
        raise ValueError("enabled must be a bool")
    return e


def _check_ids(ids):
    if isinstance(ids, (str, bytes)):
        raise ValueError("allow/deny must be an iterable of ids, not str/bytes")
    try:
        out = frozenset(ids)  # may raise midway: nothing has been committed yet
    except Exception as e:
        raise ValueError("allow/deny not a usable iterable") from e
    if not all(_nonempty_str(u) for u in out):
        raise ValueError("user ids must be non-empty str")
    return out


def _check_cycle(flags, name, dep):
    """flags: name -> record. Walk dep chain from `dep`; reaching `name` or looping = cycle."""
    seen = set()
    cur = dep
    while cur is not None:
        if cur == name or cur in seen:
            raise ValueError("circular dependency")
        seen.add(cur)
        cur = flags[cur]["depends_on"]


def _bucket_on(name, user_id, rollout):
    h = hashlib.sha256(f"{name}:{user_id}".encode()).hexdigest()
    return int(h[:8], 16) % 10000 < round(rollout * 100)


class FlagStore:
    def __init__(self):
        self._lock = threading.RLock()
        self._flags = {}  # replaced wholesale on every write (copy-on-write)

    @staticmethod
    def _record(rollout, enabled, depends_on, allow, deny):
        return {"rollout": _check_rollout(rollout), "enabled": _check_enabled(enabled),
                "depends_on": depends_on, "allow": _check_ids(allow), "deny": _check_ids(deny)}

    def define(self, name, rollout=0, enabled=True, depends_on=None, allow=(), deny=()):
        if not _nonempty_str(name):
            raise ValueError("name must be a non-empty str")
        rec = self._record(rollout, enabled, depends_on, allow, deny)
        with self._lock:
            if depends_on is not None:
                if not _nonempty_str(depends_on) or depends_on == name \
                        or depends_on not in self._flags:
                    raise ValueError("depends_on must be another already-defined flag")
            new = dict(self._flags)
            new[name] = rec
            if depends_on is not None:
                _check_cycle(new, name, depends_on)
            self._flags = new  # single commit step

    def _change(self, name, field, value):
        with self._lock:
            if not isinstance(name, str) or name not in self._flags:
                raise ValueError("unknown flag")
            value = (_check_rollout if field == "rollout" else _check_enabled)(value)
            prev = self._flags[name][field]
            new = dict(self._flags)
            new[name] = dict(new[name], **{field: value})
            self._flags = new
            return prev

    def set_rollout(self, name, rollout):
        return self._change(name, "rollout", rollout)

    def set_enabled(self, name, enabled):
        return self._change(name, "enabled", enabled)

    def remove(self, name):
        with self._lock:
            if not isinstance(name, str) or name not in self._flags:
                raise ValueError("unknown flag")  # reading: strict, not idempotent
            deps = sorted(n for n, r in self._flags.items() if r["depends_on"] == name)
            if deps:
                raise ValueError(f"flag is a dependency of: {deps}")
            new = dict(self._flags)
            del new[name]
            self._flags = new

    def evaluate(self, name, user_id):
        try:
            if not isinstance(name, str) or not _nonempty_str(user_id):
                return False
            with self._lock:
                flags = self._flags  # immutable-by-convention snapshot
            seen = set()
            cur = name
            while cur is not None:  # iterative: no recursion limit on long chains
                rec = flags.get(cur)
                if rec is None or cur in seen:
                    return False
                seen.add(cur)
                if not rec["enabled"] or user_id in rec["deny"]:
                    return False
                if user_id not in rec["allow"] and not _bucket_on(cur, user_id, rec["rollout"]):
                    return False
                cur = rec["depends_on"]
            return True
        except Exception:
            return False

    def snapshot(self):
        with self._lock:
            return {"version": 1, "flags": {
                n: {"rollout": r["rollout"], "enabled": r["enabled"],
                    "depends_on": r["depends_on"],
                    "allow": sorted(r["allow"]), "deny": sorted(r["deny"])}
                for n, r in self._flags.items()}}

    def load(self, snap):
        """All-or-nothing: validate and build everything first, then swap once."""
        if not isinstance(snap, dict) or set(snap) != {"version", "flags"} \
                or type(snap["version"]) is not int or snap["version"] != 1 \
                or not isinstance(snap["flags"], dict):
            raise ValueError("bad snapshot envelope")
        new = {}
        for n, f in snap["flags"].items():
            if not _nonempty_str(n) or not isinstance(f, dict) or set(f) != set(_KEYS):
                raise ValueError("bad flag entry")
            new[n] = self._record(f["rollout"], f["enabled"], f["depends_on"], f["allow"], f["deny"])
        for n, r in new.items():
            d = r["depends_on"]
            if d is not None and (not _nonempty_str(d) or d == n or d not in new):
                raise ValueError("depends_on must name another flag in the snapshot")
        for n, r in new.items():
            if r["depends_on"] is not None:
                _check_cycle(new, n, r["depends_on"])
        with self._lock:
            self._flags = new  # single commit step
