"""Tenant-scoped in-memory search (stdlib only). See requirements R1-R5, E1-E4."""
import re
import threading
from collections import Counter

_TERM = re.compile(r"[a-z0-9]+")
_ACL_TYPES = (list, tuple, set, frozenset)


def _terms(s):
    return _TERM.findall(s.lower())


def _need_str(v, name, allow_empty=False):
    if not isinstance(v, str) or (not v and not allow_empty):
        raise ValueError("%s must be a %sstr" % (name, "" if allow_empty else "non-empty "))


def _check_acl(acl):
    """Return None or a frozenset copy; ValueError on anything else."""
    if acl is None:
        return None
    if not isinstance(acl, _ACL_TYPES):  # a bare str is not in _ACL_TYPES
        raise ValueError("acl must be None, list, tuple, set or frozenset")
    items = list(acl)  # one pass; the caller's collection is never kept
    for p in items:
        _need_str(p, "acl entry")
    return frozenset(items)


def _check_limit(limit):
    if limit is None:
        return
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be None or an int >= 0")


class _Doc:
    __slots__ = ("text", "counts", "acl")

    def __init__(self, text, acl):
        self.text = text
        self.counts = Counter(_terms(text))
        self.acl = acl


def _visible(doc, principal):
    return doc.acl is None or (principal is not None and principal in doc.acl)


class SearchIndex:
    def __init__(self, ranker=None):
        self._ranker = ranker
        self._lock = threading.RLock()
        self._tenants = {}  # tenant -> {doc_id: _Doc}; exact, case-sensitive keys

    def add(self, tenant, doc_id, text, acl=None):
        _need_str(tenant, "tenant")
        _need_str(doc_id, "doc_id")
        _need_str(text, "text", allow_empty=True)
        acl = _check_acl(acl)
        doc = _Doc(text, acl)  # tokenise outside the lock
        with self._lock:
            docs = self._tenants.setdefault(tenant, {})
            if doc_id in docs:
                return False
            docs[doc_id] = doc
            return True

    def remove(self, tenant, doc_id):
        _need_str(tenant, "tenant")
        _need_str(doc_id, "doc_id")
        with self._lock:
            docs = self._tenants.get(tenant)
            if not docs or doc_id not in docs:
                return False
            del docs[doc_id]
            if not docs:
                del self._tenants[tenant]
            return True

    def set_acl(self, tenant, doc_id, acl):
        _need_str(tenant, "tenant")
        _need_str(doc_id, "doc_id")
        acl = _check_acl(acl)
        with self._lock:
            doc = self._tenants.get(tenant, {}).get(doc_id)
            if doc is None:
                return False
            doc.acl = acl
            return True

    def search(self, tenant, query, principal=None, limit=None):
        _need_str(tenant, "tenant")
        _need_str(query, "query", allow_empty=True)
        if principal is not None:
            _need_str(principal, "principal")
        _check_limit(limit)
        terms = set(_terms(query))
        if not terms or limit == 0:
            return []
        with self._lock:
            # visibility first (E4), then match, then order (R2)
            hits = []
            for doc_id, doc in self._tenants.get(tenant, {}).items():
                if _visible(doc, principal) and all(t in doc.counts for t in terms):
                    hits.append((-sum(doc.counts[t] for t in terms), doc_id, doc))
            hits.sort(key=lambda h: (h[0], h[1]))
            ordered = [h[1] for h in hits]
            snapshot = {h[1]: h[2] for h in hits}
            texts = [(h[1], h[2].text) for h in hits]
        ranker = self._ranker
        if ranker is not None and ordered:
            # called outside the lock: a slow or re-entrant ranker must not block the index
            ordered = self._apply_ranker(ranker, tenant, query, texts, ordered)
            with self._lock:  # re-check: a remove / set_acl during the ranker call wins
                cur = self._tenants.get(tenant, {})
                ordered = [d for d in ordered
                           if cur.get(d) is snapshot[d] and _visible(snapshot[d], principal)]
        return ordered if limit is None else ordered[:limit]

    @staticmethod
    def _apply_ranker(ranker, tenant, query, texts, default):
        try:
            out = ranker(tenant, query, list(texts))
            if not isinstance(out, (list, tuple)):
                return default
            known = set(default)
            seen, first = set(), []
            for e in out:
                if isinstance(e, str) and e in known and e not in seen:
                    seen.add(e)
                    first.append(e)
        except Exception:  # ranker outage or a hostile return value: default order
            return default
        return first + [d for d in default if d not in seen]
