"""Tenant-scoped in-memory search index (stdlib only).

R1-R5 base rules, E1 ranker fallback, E2 hostile input, E4 per-document ACL.
shortcut: search is a linear scan of one tenant under one lock; add an inverted index if tenants get large.
"""
import re
import threading
from collections import Counter

_ACL_TYPES = (list, tuple, set, frozenset)


def _name(v):
    if not isinstance(v, str) or not v:
        raise ValueError("must be a non-empty str")


def _terms(s):
    return re.findall(r"[a-z0-9]+", s.lower())


def _acl(acl):
    """Validate and copy an acl; None stays None, else a frozenset of non-empty str."""
    if acl is None:
        return None
    if not isinstance(acl, _ACL_TYPES):
        raise ValueError("acl must be None, list, tuple, set or frozenset")
    for p in acl:
        _name(p)
    return frozenset(acl)


class SearchIndex:
    def __init__(self, ranker=None):
        self._ranker = ranker
        self._lock = threading.RLock()
        self._docs = {}  # tenant -> {doc_id: [text, Counter, acl]}

    def add(self, tenant, doc_id, text, acl=None):
        _name(tenant)
        _name(doc_id)
        if not isinstance(text, str):
            raise ValueError("text must be str")
        acl = _acl(acl)
        with self._lock:
            d = self._docs.setdefault(tenant, {})
            if doc_id in d:
                return False
            d[doc_id] = [text, Counter(_terms(text)), acl]
            return True

    def remove(self, tenant, doc_id):
        _name(tenant)
        _name(doc_id)
        with self._lock:
            return self._docs.get(tenant, {}).pop(doc_id, None) is not None

    def set_acl(self, tenant, doc_id, acl):
        _name(tenant)
        _name(doc_id)
        acl = _acl(acl)
        with self._lock:
            doc = self._docs.get(tenant, {}).get(doc_id)
            if doc is None:
                return False
            doc[2] = acl
            return True

    def search(self, tenant, query, principal=None, limit=None):
        _name(tenant)
        if not isinstance(query, str):
            raise ValueError("query must be str")
        if principal is not None:
            _name(principal)
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 0):
            raise ValueError("bad limit")
        q = set(_terms(query))
        if not q or limit == 0:
            return []
        with self._lock:  # snapshot only visible matches; hidden docs never leave this block
            hits = [(-sum(c[t] for t in q), i, text)
                    for i, (text, c, acl) in self._docs.get(tenant, {}).items()
                    if (acl is None or (principal is not None and principal in acl))
                    and all(t in c for t in q)]
        hits.sort(key=lambda h: (h[0], h[1]))
        ids = [h[1] for h in hits]
        if ids and self._ranker is not None:
            ids = self._rank(tenant, query, hits, ids)
        return ids if limit is None else ids[:limit]

    def _rank(self, tenant, query, hits, default):
        try:  # called outside the lock so a ranker may re-enter the index
            got = self._ranker(tenant, query, [(i, text) for _, i, text in hits])
        except Exception:
            return default
        if not isinstance(got, (list, tuple)):
            return default
        known, out = set(default), []
        seen = set()
        for e in got:
            if isinstance(e, str) and e in known and e not in seen:
                seen.add(e)
                out.append(e)
        return out + [i for i in default if i not in seen]
