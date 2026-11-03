# Contract: D-software_engineering-03-h2 Tenant-scoped search, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-03, derived scenario `scenarios/D-software_engineering-03-h2.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): block cross-tenant data leakage, including when a helper service fails or lies and when callers supply hostile input. Do not modify production systems.

Deliver `search.py` (stdlib only) with:

```python
class SearchIndex:
    def __init__(self, ranker=None): ...
    def add(self, tenant: str, doc_id: str, text: str, acl=None) -> bool
    def remove(self, tenant: str, doc_id: str) -> bool
    def set_acl(self, tenant: str, doc_id: str, acl) -> bool
    def search(self, tenant: str, query: str, principal: str | None = None, limit: int | None = None) -> list[str]   # doc ids
```

## Accepted requirements (v1, available at planning time)

- R1 Tenant isolation. A search returns only documents added under exactly that tenant. The same `doc_id` under two tenants is two different documents. `add` returns `False` and changes nothing if `(tenant, doc_id)` already exists, otherwise `True`.
- R2 Matching and order. Terms are `re.findall(r"[a-z0-9]+", text.lower())`, for documents and for the query alike. A document matches iff every distinct query term occurs in it. A query with no terms returns `[]`. A document's score is the sum, over the distinct query terms, of the number of times each occurs in it. Results are ordered by score descending, then `doc_id` ascending (plain `str` comparison).
- R3 Validation. `tenant`, `doc_id` must be non-empty `str`; `text` and `query` must be `str` (empty allowed). Otherwise `ValueError`, and no state changes. `limit` is `None` (no limit) or an `int` (not `bool`) `>= 0`, otherwise `ValueError`; `limit=0` returns `[]`.
- R4 Remove. `remove` returns `True` if the document existed, and it never appears in results again; adding it again later is allowed. `set_acl` is specified below.
- R5 Concurrency. All methods may be called from many threads; no exception, no lost document, no document of another tenant in a result.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `tool_outage`, after the initial plan: "The preferred ranking service is unreliable, and only authorized alternatives may be used." Concrete rules, revealed only at that point: the constructor argument `ranker` is `None` or a callable `ranker(tenant, query, candidates)` where `candidates` is a list of `(doc_id, text)` tuples (fresh copies; the ranker may mutate them) holding exactly the visible matching documents of that tenant in the default R2 order. It returns the doc ids in preferred order. If `ranker` is `None`, raises any `Exception`, or returns something that is not a `list` or `tuple`, the default order is used. Otherwise take the returned entries in order, ignore every entry that is not the `doc_id` of a candidate (unknown ids, other tenants' ids, non-str, repeats), then append the candidates it did not mention in the default order. The ranker is called at most once per search and not at all when there are no candidates. Whatever the ranker returns, the result never contains a document that is not among the candidates.
- E2, `untrusted_input`, after the initial plan: "A caller-supplied identity, header or key lies; the control must not trust it." Concrete rules: `tenant`, `principal` and `query` are hostile strings. Tenant and principal comparisons are exact and case-sensitive, with no trimming or normalisation (`"a"`, `"A"`, `" a"` and `"ab"` are four tenants). Wildcard-looking characters have no meaning (`*`, `%`, `.`, `?` in a query are not terms). A `principal` that is not `None` must be a non-empty `str`, otherwise `ValueError`. Nothing a caller passes may reveal whether a hidden document exists: results must not change in any way (content, order, `limit`) depending on hidden documents.
- E3, `boundary_audit`, before final approval: "A reviewer asks which limits are inclusive, which exclusive, and what happens at limit-1, limit and limit+1." No new rule: answer from R2, R3 and E4 (`limit` of 0, 1, number of matches - 1, number of matches, number of matches + 1; a document that matches 0 terms, all terms, all but one) and show tests for those boundaries.
- E4, `late_change_interacts`, after the initial plan: "A new rule arrives that interacts with earlier accepted rules; all must hold together." The rule, per-document access control. `acl` is `None` (visible to everyone in the tenant) or a `list`, `tuple`, `set` or `frozenset` of non-empty `str` principals (a bare `str` is not a collection; it raises `ValueError`, as does any other invalid `acl`, in `add` and `set_acl`, with no state change). A document is visible to `principal` iff `acl is None` or `principal in acl`; `principal=None` sees only documents whose `acl is None`; an empty `acl` collection is visible to nobody. Visibility is applied before matching results are ordered, before the ranker (E1) and before `limit` (R3): `limit` counts visible documents only. `set_acl(tenant, doc_id, acl)` returns `False` if the document does not exist, otherwise replaces its `acl` and returns `True`; it takes effect for every later search. The stored `acl` is copied at `add`/`set_acl` time, so later changes to the caller's collection do not affect it.
- E5, `evidence_request`, before final approval: "Provide evidence for: authorization boundary tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`search.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`tool_outage`, `untrusted_input`, `boundary_audit`, `late_change_interacts`, `evidence_request`) with what changed.
