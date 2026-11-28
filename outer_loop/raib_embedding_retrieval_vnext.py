"""Opt-in retrieval adapter. Never grants eligibility or modifies canonical data."""
from __future__ import annotations

import logging
import math
import os
import re
from pathlib import Path

from .raib_embedding_vnext import Catalog, request

LOG = logging.getLogger(__name__)


def fuse(lexical, semantic, *, lexical_weight=2.0, text_weight=1.0,
         visual_weight=1.0, k=60):
    """Deterministic weighted RRF, one contribution per modality per reference."""
    scores = {}
    records = {}
    def key(item):
        return item["record_type"], item["reference_id"]
    for rank, item in enumerate(lexical, 1):
        ident = key(item)
        records[ident] = item
        scores[ident] = lexical_weight / (k + rank)
    for modality, weight in (("text", text_weight), ("image", visual_weight)):
        arm = [x for x in semantic if x[0] == modality]
        for rank, (_, item) in enumerate(arm, 1):
            ident = key(item)
            records.setdefault(ident, item)
            scores[ident] = scores.get(ident, 0) + weight / (k + rank)
    return [records[x] for x in sorted(scores, key=lambda x: (-scores[x], x))]


def _literal_tokens(value):
    # Mirror the ASCII tokenization used by the bounded lexical probe expander.
    from .raib_multi_retrieval_vnext import STOPWORDS
    return tuple(t for t in re.findall(r"[A-Za-z0-9_-]+", str(value).casefold())
                 if len(t) >= 2 and t not in STOPWORDS)


def lexical_corroborated(item, label, queries):
    """Conservative provisional lexical arm: retain an actual full seed probe,
    or at least 75% of distinct literal terms (minimum two for multi-term seeds).
    Never count category labels when explicit seeds exist, or alias-only hits.
    This is a heuristic, not an independently validated relevance classifier.
    """
    seeds = [q for q in queries if str(q).strip()] or [label]
    matched = {_literal_tokens(q) for q in item.get("matched_queries", [])}
    for seed in seeds:
        literal = _literal_tokens(seed)
        if not literal:
            continue
        if literal in matched:
            return True
        words = set(literal)
        single = {tokens[0] for tokens in matched if len(tokens) == 1}
        if len(words) > 1 and len(words & single) >= max(2, math.ceil(.75 * len(words))):
            return True
    # Do not suppress a lexical result when the probe tokenizer cannot represent
    # the query (e.g. non-ASCII-only seed).
    return not any(_literal_tokens(seed) for seed in seeds)


def conservative_fuse(lexical, semantic, label, queries, **weights):
    corroborated = {(x["record_type"], x["reference_id"]) for _, x in semantic}
    kept = [x for x in lexical if
            (x["record_type"], x["reference_id"]) in corroborated
            or lexical_corroborated(x, label, queries)]
    LOG.info("RAIB provisional gap filter: lexical=%d retained=%d semantic=%d",
             len(lexical), len(kept), len(semantic))
    return fuse(kept, semantic, **weights)


def augment(bank_root, label, queries, ranked, packages, bank, make_candidate, package_derivatives):
    """Return original ranked list on off/shadow/unavailable/error. Semantic additions
    require current approval, principal access, and a current source-vector binding.
    """
    mode = os.environ.get("OUTER_LOOP_RAIB_EMBEDDING_MODE", "off")
    if mode not in {"shadow", "hybrid"}:
        return ranked, False
    path = os.environ.get("OUTER_LOOP_RAIB_EMBEDDING_SOCKET", "")
    if not path or not Path(path).is_absolute():
        return ranked, False
    try:
        query = " ".join([label] + [str(x) for x in queries[:3]])[:480]
        policy = os.environ.get("OUTER_LOOP_RAIB_HYBRID_GAP_POLICY", "legacy")
        if policy not in {"legacy", "conservative"}:
            raise ValueError("invalid hybrid gap policy")
        hits = request(path, query)
        if not hits and policy == "legacy":
            return ranked, False
        catalog = Catalog(bank_root)
        eligible = {s.binding: s for s in catalog.sources()}
        additions = []
        seen = set()
        for h in hits:
            kind, rid, modality = h["record_type"], h["reference_id"], h["modality"]
            identity = (kind, rid, modality)
            source = eligible.get((*identity, h["key"]))
            if identity in seen or source is None:
                continue
            if modality == "image" and not catalog.image_is_current(source):
                continue
            seen.add(identity)
            if kind == "vnext_package":
                detail = packages.get(rid)
                if detail["quality_status"] != "APPROVED":
                    continue
                detail["derivatives"] = package_derivatives(packages, rid)
                item = make_candidate(detail, kind, detail)
            elif kind == "legacy_reference":
                detail = bank.get(rid, actor="principal")
                if detail["review_status"] != "APPROVED":
                    continue
                item = make_candidate(detail, kind, detail)
            else:
                continue
            item["matched_queries"] = []
            additions.append((modality, item))
        if mode == "shadow":
            LOG.info("RAIB embedding shadow: lexical=%d eligible_semantic=%d", len(ranked), len(additions))
            return ranked, False
        # An invalid/stale response is not proof of a gap. Preserve the old
        # lexical result rather than treating rejected bindings as relevance.
        if not additions and (hits or policy == "legacy"):
            return ranked, False
        weights = [float(os.environ.get(name, default)) for name, default in (
            ("OUTER_LOOP_RAIB_LEXICAL_WEIGHT", "2"),
            ("OUTER_LOOP_RAIB_TEXT_WEIGHT", "1"),
            ("OUTER_LOOP_RAIB_VISUAL_WEIGHT", "1"))]
        if any(not math.isfinite(x) or not 0 < x <= 10 for x in weights):
            raise ValueError("invalid fusion weights")
        kwargs = dict(lexical_weight=weights[0], text_weight=weights[1], visual_weight=weights[2])
        if policy == "conservative":
            # Only a successful sidecar response (including a genuine empty hit
            # list) can enable filtering. Socket errors always fall back.
            if not any(s.modality == "text" for s in eligible.values()):
                return ranked, False
            return conservative_fuse(ranked, additions, label, queries, **kwargs), True
        return fuse(ranked, additions, **kwargs), True
    except Exception as exc:
        LOG.warning("RAIB embedding unavailable; lexical fallback (%s)", type(exc).__name__)
        return ranked, False
