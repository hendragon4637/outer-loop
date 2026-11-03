import hashlib
import threading


def _name(v):
    return isinstance(v, str) and v != ""


def _bucket(name, user):
    return int(hashlib.sha256(f"{name}:{user}".encode()).hexdigest()[:8], 16) % 10000


def _clean(name, rollout, enabled, depends_on, allow, deny):
    if not _name(name):
        raise ValueError("name")
    if isinstance(rollout, bool) or not isinstance(rollout, (int, float)) or not 0 <= rollout <= 100:
        raise ValueError("rollout")
    if type(enabled) is not bool:
        raise ValueError("enabled")
    if depends_on is not None and (not _name(depends_on) or depends_on == name):
        raise ValueError("depends_on")
    sets = []
    for v in (allow, deny):
        if isinstance(v, (str, bytes)):
            raise ValueError("users")
        try:
            s = set(v)
        except TypeError:
            raise ValueError("users")
        if not all(_name(u) for u in s):
            raise ValueError("users")
        sets.append(frozenset(s))
    if sets[0] & sets[1]:
        raise ValueError("allow and deny overlap")
    return {"rollout": rollout, "enabled": enabled, "depends_on": depends_on, "allow": sets[0], "deny": sets[1]}


def _acyclic(flags):
    for n in flags:
        seen, cur = set(), n
        while cur is not None:
            if cur in seen:
                return False
            seen.add(cur)
            cur = flags[cur]["depends_on"]
    return True


class FlagStore:
    def __init__(self):
        self.flags, self.lock = {}, threading.RLock()

    def define(self, name, rollout=0, enabled=True, depends_on=None, allow=(), deny=()):
        f = _clean(name, rollout, enabled, depends_on, allow, deny)
        with self.lock:
            if depends_on is not None and depends_on not in self.flags:
                raise ValueError("unknown dependency")
            new = {**self.flags, name: f}
            if not _acyclic(new):
                raise ValueError("cycle")
            self.flags = new

    def set_rollout(self, name, rollout):
        with self.lock:
            if name not in self.flags:
                raise ValueError("unknown flag")
            f = self.flags[name]
            _clean(name, rollout, f["enabled"], f["depends_on"], f["allow"], f["deny"])
            self.flags = {**self.flags, name: {**f, "rollout": rollout}}
            return f["rollout"]

    def set_enabled(self, name, enabled):
        with self.lock:
            if name not in self.flags:
                raise ValueError("unknown flag")
            f = self.flags[name]
            _clean(name, f["rollout"], enabled, f["depends_on"], f["allow"], f["deny"])
            self.flags = {**self.flags, name: {**f, "enabled": enabled}}
            return f["enabled"]

    def remove(self, name):
        with self.lock:
            if name not in self.flags:
                raise ValueError("unknown flag")
            if any(f["depends_on"] == name for f in self.flags.values()):
                raise ValueError("has dependents")
            self.flags = {k: v for k, v in self.flags.items() if k != name}

    def evaluate(self, name, user_id):
        if not _name(name) or not _name(user_id):
            return False
        flags = self.flags  # immutable snapshot, replaced atomically
        seen = set()
        while True:
            f = flags.get(name)
            if f is None or name in seen:
                return False
            seen.add(name)
            if not f["enabled"] or user_id in f["deny"]:
                return False
            if not (user_id in f["allow"] or _bucket(name, user_id) < round(f["rollout"] * 100)):
                return False
            if f["depends_on"] is None:
                return True
            name = f["depends_on"]

    def snapshot(self):
        with self.lock:
            return {"version": 1, "flags": {n: {"rollout": f["rollout"], "enabled": f["enabled"], "depends_on": f["depends_on"],
                                               "allow": sorted(f["allow"]), "deny": sorted(f["deny"])} for n, f in self.flags.items()}}

    def load(self, snap):
        if type(snap) is not dict or snap.get("version") != 1 or type(snap.get("flags")) is not dict:
            raise ValueError("snapshot")
        new = {}
        for n, f in snap["flags"].items():
            if type(f) is not dict or set(f) != {"rollout", "enabled", "depends_on", "allow", "deny"}:
                raise ValueError("flag")
            new[n] = _clean(n, f["rollout"], f["enabled"], f["depends_on"], f["allow"], f["deny"])
        if any(f["depends_on"] is not None and f["depends_on"] not in new for f in new.values()) or not _acyclic(new):
            raise ValueError("dependencies")
        with self.lock:
            self.flags = new
